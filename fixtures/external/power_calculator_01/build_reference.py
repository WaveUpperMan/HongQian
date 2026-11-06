"""Independent host oracle from the unmodified APK's JADX source, never IR."""
from pathlib import Path
import base64,hashlib,json,os,re,shutil,subprocess,xml.etree.ElementTree as ET
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--decoded',required=True,help='Fresh JADX --no-debug-info output from the frozen APK')
parser.add_argument('--out',required=True,help='New evidence directory; use an ASCII path on D: locally')
args=parser.parse_args()
OUT=Path(args.out).resolve(); OUT.mkdir(parents=True,exist_ok=False)
WORK=OUT/'work'; DECODE=Path(args.decoded).resolve()
SOURCE=DECODE/'sources/net/sf/calculator/sumit_calc.java'; RES=DECODE/'resources'; A='{http://schemas.android.com/apk/res/android}'
WORK.mkdir(parents=True,exist_ok=False); src=WORK/'source'; classes=WORK/'classes'; classes.mkdir()
commands=[]
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def run(args,stdin=None):
 p=subprocess.run(list(map(str,args)),input=stdin,text=True,capture_output=True,encoding='utf-8',errors='replace',timeout=90)
 i=len(commands)+1; (OUT/f'command-{i:02d}.stdout.log').write_text(p.stdout,encoding='utf-8'); (OUT/f'command-{i:02d}.stderr.log').write_text(p.stderr,encoding='utf-8')
 commands.append({'argv':list(map(str,args)),'returncode':p.returncode,'stdin_sha256':hashlib.sha256(stdin.encode()).hexdigest() if stdin is not None else None,'stdout_sha256':hashlib.sha256(p.stdout.encode()).hexdigest(),'stderr_sha256':hashlib.sha256(p.stderr.encode()).hexdigest()}); (OUT/'commands.json').write_text(json.dumps(commands,indent=2)+'\n',encoding='utf-8')
 if p.returncode:raise RuntimeError('Reference command failed, see recorded logs')
 return p.stdout
stubs={
'android/os/Bundle.java':'package android.os; public class Bundle {}',
'android/view/View.java':'package android.view; public class View { public interface OnClickListener { void onClick(View v); } private OnClickListener listener; public void setOnClickListener(OnClickListener l){listener=l;} public boolean performClick(){if(listener==null)return false;listener.onClick(this);return true;} }',
'android/widget/TextView.java':'package android.widget; public class TextView extends android.view.View { private CharSequence text=""; public void setText(CharSequence s){text=s;} public CharSequence getText(){return text;} }',
'android/text/Editable.java':'package android.text; public class Editable implements CharSequence { private final String s; public Editable(String x){s=x;} public int length(){return s.length();} public char charAt(int i){return s.charAt(i);} public CharSequence subSequence(int a,int b){return s.subSequence(a,b);} public String toString(){return s;} }',
'android/widget/EditText.java':'package android.widget; public class EditText extends TextView { public android.text.Editable getText(){return new android.text.Editable(super.getText().toString());} }',
'android/widget/Button.java':'package android.widget; public class Button extends TextView {}',
'android/app/Activity.java':'package android.app; public class Activity { public java.util.Map<Integer,android.view.View> views=new java.util.LinkedHashMap<>(); public void onCreate(android.os.Bundle b){} public void setContentView(int id){} public android.view.View findViewById(int id){android.view.View v=views.get(id);if(v==null)throw new IllegalArgumentException("unknown widget");return v;} }'}
for relative,text in stubs.items():
 p=src/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
for name in ['sumit_calc.java','R.java']:
 p=src/'net/sf/calculator'/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(DECODE/'sources/net/sf/calculator'/name,p)
strings={e.attrib['name']:''.join(e.itertext()) for e in ET.parse(RES/'res/values/strings.xml').getroot() if e.tag=='string'}
ids={name:int(value,16) for name,value in re.findall(r'public static final int ([A-Za-z0-9_]+) = (0x[0-9a-f]+);',(DECODE/'sources/net/sf/calculator/R.java').read_text(encoding='utf-8'))}
controls=[]
def layout(e,position='root'):
 ident=e.get(A+'id','').rsplit('/',1)[-1] or position
 types={'TableLayout':'column','TableRow':'row','TextView':'text','EditText':'input','Button':'button'}
 text=e.get(A+'text','');text=strings[text.split('/',1)[1]] if text.startswith('@string/') else text
 node={'id':ident,'type':types[e.tag],'text':text}
 if e.tag in ('TableLayout','TableRow'):node['children']=[layout(child,f'{ident}_{i}') for i,child in enumerate(e)]
 else:controls.append({'id':ident,'android_type':e.tag,'resource_id':ids[ident] if e.get(A+'id') else -len(controls)-1,'text':text})
 return node
ui=layout(ET.parse(RES/'res/layout/main.xml').getroot())
b64=lambda s:base64.b64encode(s.encode()).decode()
setup=[]
for x in controls:
 setup.append('add("'+x['id']+'",'+str(x['resource_id'])+',new android.widget.'+x['android_type']+'(),"'+b64(x['text'])+'");')
harness='''import java.io.*;import java.util.*;import java.nio.charset.StandardCharsets;import java.util.Base64;
public class Oracle {
 static net.sf.calculator.sumit_calc activity;
 static LinkedHashMap<String,android.widget.TextView> controls;
 static void add(String name,int id,android.widget.TextView view,String text){view.setText(new String(Base64.getDecoder().decode(text),StandardCharsets.UTF_8));activity.views.put(id,view);controls.put(name,view);}
 static void start(){activity=new net.sf.calculator.sumit_calc();controls=new LinkedHashMap<>(); SETUP activity.onCreate(new android.os.Bundle());}
 static void snapshot(){StringJoiner result=new StringJoiner("\\t","HQ:","");for(android.widget.TextView v:controls.values())result.add(Base64.getEncoder().encodeToString(v.getText().toString().getBytes(StandardCharsets.UTF_8)));System.out.println(result.toString());}
 public static void main(String[] args)throws Exception{BufferedReader in=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));String line;while((line=in.readLine())!=null){String[] p=line.split("\\t",-1);if(p[0].equals("START"))start();else if(p[0].equals("INPUT"))controls.get(p[1]).setText(new String(Base64.getDecoder().decode(p[2]),StandardCharsets.UTF_8));else if(p[0].equals("CLICK")){if(!controls.get(p[1]).performClick())throw new IllegalStateException("listener not registered");}else throw new IllegalArgumentException("unknown action");snapshot();}}
}'''.replace('SETUP',' '.join(setup))
(src/'Oracle.java').write_text(harness,encoding='utf-8')
run(['javac','-encoding','UTF-8','-source','8','-target','8','-d',classes,*src.rglob('*.java')])
ui_inputs=[('initial_zero','0','0','0'),('whole','1000','100','100'),('fraction','10','3','0'),('negative_result','1','3','10'),('positive_infinity','1','0','0'),('negative_infinity','0','0','1'),('zero_over_zero','10','0','10'),('int32_boundary','2147483648','1','0'),('format_upper_threshold','10000000','1','0'),('format_lower_threshold','1','10000','0'),('empty_bill','','3','1'),('empty_units','3','','1'),('empty_rent','3','2',''),('leading_zero','0000000005','1','0'),('overflow_digits','9'*400,'1','0'),('big_integer_rounding','9007199254740993','1','0')]
api_inputs=[('space_decimal',' 12.5 ','2','0'),('negative_decimal','-12.5','2','0'),('leading_plus','+12.5','2','0'),('scientific','1e3','2','0'),('hex_float','0x1.8p1','1','0'),('nan','NaN','1','0'),('negative_nan','-NaN','1','0'),('infinity','Infinity','1','0'),('minus_infinity','-Infinity','1','0'),('signed_zero','-0.0','1','0'),('negative_zero_divisor','1','-0.0','0'),('invalid_text','hello','1','0'),('lower_nan','nan','1','0'),('underscore','1_0','1','0'),('fullwidth','１２','1','0'),('float_suffix','1f','1','0'),('double_suffix','1d','1','0'),('subnormal','5e-324','1','0'),('minimum_normal','2.2250738585072014e-308','1','0'),('largest_finite','1.7976931348623157e308','1','0'),('overflow_exponent','1e309','1','0'),('underflow_exponent','1e-400','1','0'),('whitespace','\t2\r\n','1','0'),('nb_space','\u00a02','1','0'),('nan_subtraction','Infinity','1','Infinity'),('infinite_divisor','1','Infinity','0'),('negative_infinite_divisor','1','-Infinity','0'),('exact_milli','1','1000','0'),('threshold_below','9999999','1','0'),('empty','','1','0')]
for bill in ('0','1','2','5','9','100','999999999'):
 for units in ('0','1','3','10'):
  ui_inputs.append((f'grid_{bill}_{units}',bill,units,'2'))
all_traces=[];lines=[]
for group,items in [('ui_digits',ui_inputs),('api_arbitrary_text',api_inputs)]:
 for name,bill,units,rent in items:
  actions=[{'type':'start'},{'type':'input','target':'editText','value':bill},{'type':'input','target':'editText1','value':units},{'type':'input','target':'editText2','value':rent},{'type':'click','target':'costperunitbtn'},{'type':'click','target':'costperunitbtn'}]
  if group=='ui_digits':assert all(not a.get('value') or a['value'].isascii() and a['value'].isdigit() for a in actions if a['type']=='input')
  all_traces.append({'group':group,'name':name,'actions':actions})
  for a in actions:
   lines.append('START' if a['type']=='start' else 'CLICK\t'+a['target'] if a['type']=='click' else 'INPUT\t'+a['target']+'\t'+b64(a['value']))
stdin='\n'.join(lines)+'\n';(OUT/'reference-input.tsv').write_text(stdin,encoding='utf-8'); stdout=run(['java','-cp',classes,'Oracle'],stdin)
snapshots=[line[3:].split('\t') for line in stdout.splitlines() if line.startswith('HQ:')]
assert len(snapshots)==len(lines)
index=0
for trace in all_traces:
 trace['steps']=[]
 for action in trace.pop('actions'):
  values=snapshots[index];index+=1;assert len(values)==len(controls)
  observed={c['id']:base64.b64decode(value).decode('utf-8') for c,value in zip(controls,values)}
  trace['steps'].append({'action':action,'widgets':observed})
oracle={'source_apk_sha256':'b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f','reference':'APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS','not_original_jvm_class':True,'source_java_path':str(SOURCE),'source_java_sha256':digest(SOURCE),'scope':'HOST_ONLY; not Android device execution; no converter IR used','ui_filter_scope':'ui_digits traces use ASCII digits or empty only; api_arbitrary_text programmatically assigns text and bypasses Android input filters','layout':ui,'controls':controls,'traces':all_traces,'snapshots':len(snapshots),'ui_traces':len(ui_inputs),'api_traces':len(api_inputs),'javac_sources':{str(p.relative_to(src)):digest(p) for p in src.rglob('*.java')},'original_class_match':'Upstream HEAD source/classes are org.sumitbisht; APK 0.1 is net.sf.calculator. Full two-commit history checked; no matching original JVM class was found.'}
(OUT/'oracle.json').write_text(json.dumps(oracle,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
summary={'passed':True,'ui_traces':len(ui_inputs),'api_traces':len(api_inputs),'snapshots':len(snapshots),'oracle_sha256':digest(OUT/'oracle.json'),'source_java_sha256':digest(SOURCE),'work_directory':str(WORK),'oracle_path':str(OUT/'oracle.json')}
(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(summary,ensure_ascii=False,indent=2))

# Compare only the frozen UI domain; reference expectations never use HongQian IR.
ui_reference={'schema_version':'1.0','case_name':'power_calculator_01',
 'source_apk_sha256':oracle['source_apk_sha256'],'reference_scope':oracle['reference'],
 'traces':[{'name':t['name'],'steps':[{'action':s['action'],'text':s['widgets']} for s in t['steps']]}
           for t in oracle['traces'] if t['group']=='ui_digits']}
frozen=json.loads((Path(__file__).parent/'ui-oracle.json').read_text(encoding='utf-8'))
assert ui_reference['traces']==frozen['traces'], 'JVM reference no longer matches frozen UI expectations'
(OUT/'ui-oracle.json').write_text(json.dumps(ui_reference,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('All 44 frozen UI traces / 264 snapshots match the fresh JVM reference.')
