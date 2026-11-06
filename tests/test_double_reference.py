"""JDK/Node HOST-only binary64 comparisons; no mobile execution is asserted."""
import hashlib
import json
import math
import random
import re
import shutil
import struct
import subprocess

import pytest

from hongqian.floating import ARKTS_DOUBLE, double_string, parse_digit_double


def bits(value):
    return struct.pack('>d', value).hex()


@pytest.fixture(scope='module')
def reference_processes(tmp_path_factory):
    if not shutil.which('java') or not shutil.which('node'):
        pytest.skip('JDK and Node required for independent binary64 reference')
    directory = tmp_path_factory.mktemp('double-reference')
    source = directory / 'DoubleTextProbe.java'
    source.write_text('''import java.io.*;
import java.nio.charset.StandardCharsets;
public class DoubleTextProbe {
 public static void main(String[] args)throws Exception {
  BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
  String line;
  while((line=input.readLine())!=null) {
   if(args[0].equals("format")) {
    double value=Double.longBitsToDouble(Long.parseUnsignedLong(line,16));
    System.out.println(Double.toString(value));
   } else {
    try {
     double value=Double.parseDouble(line);
     System.out.printf("%016x%n",Double.doubleToRawLongBits(value));
    } catch(NumberFormatException error) { System.out.println("error"); }
   }
  }
 }
}''', encoding='utf-8')
    # Execute the production ArkTS helper after removing only scalar/array type
    # annotations. Do not substitute a second implementation of its algorithm.
    javascript = re.sub(r':\s*(?:number|string|boolean|void)(?:\[\])?', '', ARKTS_DOUBLE)
    script = directory / 'double-probe.js'
    script.write_text(javascript + r'''
const fs = require('fs');
const lines = fs.readFileSync(0, 'utf8').split(/\r?\n/);
if (lines[lines.length - 1] === '') lines.pop();
for (const line of lines) {
 if (process.argv[2] === 'format') {
  console.log(JavaDouble.text(Buffer.from(line, 'hex').readDoubleBE(0)));
 } else {
  try {
   const result = Buffer.alloc(8);
   result.writeDoubleBE(JavaDouble.parseDigits(line), 0);
   console.log(result.toString('hex'));
  } catch (error) { console.log('error'); }
 }
}
''', encoding='utf-8')
    versions = {}
    for name, command in [('java', ['java', '-version']), ('node', ['node', '--version'])]:
        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', timeout=30)
        assert result.returncode == 0, result.stderr
        versions[name] = (result.stdout + result.stderr).strip()
    (directory / 'versions.json').write_text(json.dumps({
        **versions, 'arkts_helper_sha256': hashlib.sha256(ARKTS_DOUBLE.encode()).hexdigest()
    }, indent=2) + '\n', encoding='utf-8')

    def execute(mode, values):
        stdin = '\n'.join(values) + '\n'
        (directory / (mode + '-input.txt')).write_text(stdin, encoding='utf-8')
        outputs = {}
        for name, command in [('jdk', ['java', str(source), mode]), ('node', ['node', str(script), mode])]:
            result = subprocess.run(command, input=stdin, capture_output=True, text=True,
                                    encoding='utf-8', timeout=90)
            (directory / (mode + '-' + name + '.stdout.log')).write_text(result.stdout, encoding='utf-8')
            (directory / (mode + '-' + name + '.stderr.log')).write_text(result.stderr, encoding='utf-8')
            (directory / (mode + '-' + name + '.execution.json')).write_text(json.dumps({
                'argv': command, 'returncode': result.returncode,
                'stdin_sha256': hashlib.sha256(stdin.encode()).hexdigest()
            }, indent=2) + '\n', encoding='utf-8')
            assert result.returncode == 0, result.stderr
            outputs[name] = result.stdout.splitlines()
            assert len(outputs[name]) == len(values)
        return directory, outputs

    return execute


def test_jdk_double_text_matches_python_and_emitted_node_for_binary64(reference_processes):
    special_bits = [
        '0000000000000000', '8000000000000000', '0000000000000001',
        '8000000000000001', '0000000000000002', '000fffffffffffff',
        '0010000000000000', '7fefffffffffffff', 'ffefffffffffffff',
        '7ff0000000000000', 'fff0000000000000', '7ff8000000000000',
        '7ff0000000000001', 'fff8000000000001'
    ]
    decimal_boundaries = []
    for exponent in (-324, -323, -308, -307, -5, -4, -3, -2, 0, 6, 7, 8, 22, 23, 24, 307, 308):
        value = float('1e' + str(exponent))
        for neighbor in (math.nextafter(value, -math.inf), value, math.nextafter(value, math.inf)):
            decimal_boundaries.extend((bits(neighbor), bits(-neighbor)))
    for value in (0.1, 0.2, 0.3, 1.0 / 3, 1e23, 2**53 - 1, 2**53, 2**53 + 2,
                  1.2345678901234567, 9999999.0, 10000000.0):
        decimal_boundaries.extend((bits(value), bits(math.nextafter(value, math.inf)),
                                   bits(math.nextafter(value, -math.inf))))
    rng = random.Random(20261105)
    cases = list(dict.fromkeys(special_bits + decimal_boundaries +
                              [f'{rng.getrandbits(64):016x}' for _ in range(10000)]))
    assert len(cases) >= 10000
    directory, outputs = reference_processes('format', cases)
    interpreted = [double_string(struct.unpack('>d', bytes.fromhex(value))[0]) for value in cases]
    mismatches = [
        {'bits': value, 'jdk': expected, 'python': python, 'node': node}
        for value, expected, python, node in zip(cases, outputs['jdk'], interpreted, outputs['node'])
        if expected != python or expected != node
    ]
    (directory / 'format-comparison.json').write_text(json.dumps({
        'scope': 'HOST_ONLY', 'cases': len(cases), 'mismatches': mismatches
    }, indent=2) + '\n', encoding='utf-8')
    assert not mismatches, json.dumps({'mismatch_count': len(mismatches), 'first': mismatches[:25]}, indent=2)


def test_jdk_digit_input_bits_match_python_and_emitted_node(reference_processes):
    cases = ['', '0', '00', '0000000001', '2147483648', '9007199254740993',
             '9' * 308, '9' * 309, '9' * 400, '0' * 2000 + '1']
    rng = random.Random(20261106)
    cases += [''.join(str(rng.randrange(10)) for _ in range(rng.randrange(1, 401))) for _ in range(1500)]
    directory, outputs = reference_processes('parse', cases)
    interpreted = []
    for text in cases:
        try:
            interpreted.append(bits(parse_digit_double(text)))
        except ValueError:
            interpreted.append('error')
    mismatches = [
        {'input': value, 'jdk': expected, 'python': python, 'node': node}
        for value, expected, python, node in zip(cases, outputs['jdk'], interpreted, outputs['node'])
        if expected != python or expected != node
    ]
    (directory / 'parse-comparison.json').write_text(json.dumps({
        'scope': 'HOST_ONLY', 'cases': len(cases), 'mismatches': mismatches
    }, indent=2) + '\n', encoding='utf-8')
    assert not mismatches, json.dumps({'mismatch_count': len(mismatches), 'first': mismatches[:10]}, indent=2)
