"""HarmonyOS Native NDK Bridge Generator (CMake + NAPI + XComponent GLES3 + OHAudio FAST + Bionic Shim).

Emits real, compilable HarmonyOS C++17 NDK sources wired into Hvigor's
`externalNativeOptions` (targeting arm64-v8a and x86_64) so the generated HAP
contains genuine compiled `libhq_native_bridge.so` binaries demonstrating:
1. Bionic/Android NDK -> HarmonyOS musl/NDK ABI shim adapters (`hq_bionic_shim.cpp`).
2. Zero-IPC direct GPU rendering and native touch dispatch via `OH_NativeXComponent`
   + EGL 1.4 + OpenGL ES 3.0 (`hq_native_bridge.cpp`).
3. Low-latency real-time audio via `OHAudio` `AUDIOSTREAM_LATENCY_MODE_FAST` with
   lock-free PCM callback & runtime `OH_AudioRenderer_GetFastStatus` reporting
   (`hq_ohaudio_engine.cpp`).
4. Microsecond-resolution touch-to-GLES-render and audio-dispatch telemetry exposed
   to ArkTS via NAPI (`getNativeMetrics`, `triggerAudioPing`, `resetNativeMetrics`).
"""
from __future__ import annotations

import json
from typing import Any


def _c_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def render_cmake_lists(package: str, elf_summary: dict[str, Any]) -> str:
    """Generate HarmonyOS CMakeLists.txt building libhq_native_bridge.so."""
    engines = ", ".join(elf_summary.get("detected_native_engines", [])) or "none"
    return (
        "# Auto-generated HarmonyOS NDK CMake build (HongQian Route-A Native Low-Latency Bridge)\n"
        f"# Source Android package: {package}\n"
        f"# Detected upstream native engines: {engines}\n"
        "# Note: Upstream proprietary C/C++ game/app source is NOT inside the APK.\n"
        "# This build compiles HongQian's real HarmonyOS NDK bridge (XComponent + GLES3 +\n"
        "# OHAudio FAST + Bionic-to-musl ABI shim) directly into libs/<abi>/libhq_native_bridge.so.\n\n"
        "cmake_minimum_required(VERSION 3.5.0)\n"
        "project(hq_native_bridge LANGUAGES CXX)\n\n"
        "set(CMAKE_CXX_STANDARD 17)\n"
        "set(CMAKE_CXX_STANDARD_REQUIRED ON)\n\n"
        "add_library(hq_native_bridge SHARED\n"
        "    hq_native_bridge.cpp\n"
        "    hq_ohaudio_engine.cpp\n"
        "    hq_bionic_shim.cpp\n"
        "    hq_ndk_bridge_stub.cpp\n"
        ")\n\n"
        "target_include_directories(hq_native_bridge PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})\n\n"
        "target_link_libraries(hq_native_bridge PUBLIC\n"
        "    ace_napi.z\n"
        "    ace_ndk.z\n"
        "    EGL\n"
        "    GLESv3\n"
        "    ohaudio\n"
        "    hilog_ndk.z\n"
        "    native_window\n"
        "    rawfile.z\n"
        ")\n"
    )


def render_bionic_shim_h() -> str:
    return """// Auto-generated HarmonyOS Bionic/Android NDK -> musl/HarmonyOS NDK ABI Shim header.
#ifndef HQ_BIONIC_SHIM_H
#define HQ_BIONIC_SHIM_H

#include <stdarg.h>
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

// Bionic __errno() -> HarmonyOS musl errno (__errno_location()) bridge
int* hq_bionic_errno(void);

// Android __android_log_print -> HarmonyOS HiLog OH_LOG_Print bridge
int hq_android_log_print(int prio, const char* tag, const char* fmt, ...);

// Android __system_property_get -> HarmonyOS safe property bridge
int hq_android_system_property_get(const char* name, char* value, size_t max_len);

// Android android_set_abort_message -> HiLog fatal record bridge
void hq_android_set_abort_message(const char* msg);

// Bionic pthread_gettid_np -> Linux/musl SYS_gettid bridge
int64_t hq_pthread_gettid(void);

// Metadata about APK-discovered ABI symbols and compiled shim adapters
int32_t hq_shim_detected_abi_symbol_count(void);
int32_t hq_shim_compiled_adapter_count(void);
const char* hq_shim_abi_arch(void);

#ifdef __cplusplus
}
#endif

#endif // HQ_BIONIC_SHIM_H
"""


def render_bionic_shim_cpp(package: str, elf_summary: dict[str, Any]) -> str:
    abi_hits = elf_summary.get("abi_symbol_hits", [])
    bionic_syms = elf_summary.get("bionic_vs_musl_symbols", [])
    detected_total = int(elf_summary.get("abi_symbol_hits_total", len(abi_hits)))
    comment_lines = [
        "// Auto-generated HarmonyOS Bionic/Android NDK -> musl/HarmonyOS NDK ABI Shim.",
        f"// Source Android package: {package}",
        f"// ELF .dynsym classified Android/Bionic undefined symbols: {detected_total} "
        f"(Bionic libc specific: {len(bionic_syms)})",
    ]
    for item in bionic_syms[:12]:
        libs = ", ".join(item.get("libraries", [])[:3])
        comment_lines.append(
            f"//   UND {item['symbol']} -> {item['harmony_target']} [{item['shim_capability']}] ({libs})"
        )

    body = f"""{chr(10).join(comment_lines)}

#include "hq_bionic_shim.h"

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <hilog/log.h>

static constexpr unsigned int HQ_LOG_DOMAIN = 0x2026;

static LogLevel MapAndroidLogLevel(int prio) {{
    // Android log priorities: 2=VERBOSE, 3=DEBUG, 4=INFO, 5=WARN, 6=ERROR, 7=FATAL
    switch (prio) {{
        case 2:
        case 3:
            return LOG_DEBUG;
        case 4:
            return LOG_INFO;
        case 5:
            return LOG_WARN;
        case 6:
            return LOG_ERROR;
        case 7:
            return LOG_FATAL;
        default:
            return LOG_INFO;
    }}
}}

extern "C" {{

int* hq_bionic_errno(void) {{
    // On musl libc, errno expands to (*__errno_location()), replacing Bionic's __errno().
    return &errno;
}}

int hq_android_log_print(int prio, const char* tag, const char* fmt, ...) {{
    char buffer[512];
    va_list ap;
    va_start(ap, fmt);
    int written = vsnprintf(buffer, sizeof(buffer), fmt ? fmt : "", ap);
    va_end(ap);
    const char* safe_tag = (tag && tag[0]) ? tag : "HongQianShim";
    OH_LOG_Print(LOG_APP, MapAndroidLogLevel(prio), HQ_LOG_DOMAIN, safe_tag, "%{{public}}s", buffer);
    return written;
}}

int hq_android_system_property_get(const char* name, char* value, size_t max_len) {{
    if (!name || !value || max_len == 0) {{
        return 0;
    }}
    const char* out = "";
    if (strcmp(name, "ro.build.os") == 0 || strcmp(name, "ro.product.brand") == 0) {{
        out = "HarmonyOS-NDK-musl";
    }} else if (strcmp(name, "ro.product.cpu.abi") == 0) {{
        out = hq_shim_abi_arch();
    }} else if (strcmp(name, "hongqian.source.package") == 0) {{
        out = "{_c_escape(package)}";
    }}
    int n = snprintf(value, max_len, "%s", out);
    return n > 0 ? n : 0;
}}

void hq_android_set_abort_message(const char* msg) {{
    OH_LOG_Print(
        LOG_APP,
        LOG_FATAL,
        HQ_LOG_DOMAIN,
        "HongQianShim",
        "android_set_abort_message bridged: %{{public}}s",
        msg ? msg : "(null)"
    );
}}

int64_t hq_pthread_gettid(void) {{
    return static_cast<int64_t>(syscall(SYS_gettid));
}}

int32_t hq_shim_detected_abi_symbol_count(void) {{
    return {detected_total};
}}

int32_t hq_shim_compiled_adapter_count(void) {{
    // 5 compiled Bionic/NDK shim functions + XComponent EGL/GLES3 + OHAudio FAST bridges
    return 7;
}}

const char* hq_shim_abi_arch(void) {{
#if defined(__aarch64__)
    return "arm64-v8a";
#elif defined(__x86_64__)
    return "x86_64";
#elif defined(__arm__)
    return "armeabi-v7a";
#else
    return "unknown";
#endif
}}

}} // extern "C"
"""
    return body


def render_ohaudio_engine_h() -> str:
    return """// Auto-generated HarmonyOS OHAudio Low-Latency (FAST Mode) Engine header.
#ifndef HQ_OHAUDIO_ENGINE_H
#define HQ_OHAUDIO_ENGINE_H

#include <atomic>
#include <cstdint>
#include <mutex>
#include <ohaudio/native_audiorenderer.h>
#include <ohaudio/native_audiostreambuilder.h>

struct HqAudioTelemetry {
    bool active = false;
    bool fastPath = false;
    int64_t callbackCount = 0;
    int64_t lastDispatchUs = 0;
    int32_t sampleRate = 48000;
};

class HqOHAudioEngine {
public:
    static HqOHAudioEngine& Instance();

    bool Start();
    void Stop();
    // Lock-free trigger safe to invoke directly inside XComponent native touch callbacks.
    void TriggerPing(float freqHz);
    HqAudioTelemetry Snapshot() const;

private:
    HqOHAudioEngine() = default;
    ~HqOHAudioEngine();

    static OH_AudioData_Callback_Result OnWriteData(
        OH_AudioRenderer* renderer,
        void* userData,
        void* audioData,
        int32_t audioDataSize);

    OH_AudioData_Callback_Result FillAudioBuffer(int16_t* samples, int32_t frameCount);

    std::mutex lifecycleMutex_;
    OH_AudioStreamBuilder* builder_ = nullptr;
    OH_AudioRenderer* renderer_ = nullptr;

    std::atomic<bool> active_{false};
    std::atomic<bool> fastPath_{false};
    std::atomic<int64_t> callbackCount_{0};
    std::atomic<int64_t> lastDispatchUs_{0};
    std::atomic<int64_t> pingTriggerNs_{0};
    std::atomic<int32_t> pingSamplesLeft_{0};
    std::atomic<int32_t> pingTotalSamples_{1920};
    std::atomic<float> pingFreqHz_{880.0f};
    double phase_ = 0.0;
};

#endif // HQ_OHAUDIO_ENGINE_H
"""


def render_ohaudio_engine_cpp() -> str:
    return """// Auto-generated HarmonyOS OHAudio Low-Latency (FAST Mode) Engine.
// Replaces container-routed OpenSL ES / AAudio / FMOD double-buffering with
// direct libohaudio.so AUDIOSTREAM_LATENCY_MODE_FAST lock-free PCM rendering.

#include "hq_ohaudio_engine.h"
#include "hq_bionic_shim.h"

#include <chrono>
#include <cmath>
#include <cstring>

namespace {
constexpr int32_t kSampleRate = 48000;
constexpr int32_t kChannels = 2;
constexpr double kTwoPi = 6.28318530717958647692;

int64_t NowSteadyNs() {
    auto now = std::chrono::steady_clock::now().time_since_epoch();
    return std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
}
} // namespace

HqOHAudioEngine& HqOHAudioEngine::Instance() {
    static HqOHAudioEngine engine;
    return engine;
}

HqOHAudioEngine::~HqOHAudioEngine() {
    Stop();
}

bool HqOHAudioEngine::Start() {
    std::lock_guard<std::mutex> lock(lifecycleMutex_);
    if (active_.load(std::memory_order_acquire)) {
        return true;
    }

    OH_AudioStream_Result res = OH_AudioStreamBuilder_Create(&builder_, AUDIOSTREAM_TYPE_RENDERER);
    if (res != AUDIOSTREAM_SUCCESS || !builder_) {
        hq_android_log_print(5, "HongQianAudio", "OHAudio builder create failed: %d", static_cast<int>(res));
        return false;
    }

    OH_AudioStreamBuilder_SetSamplingRate(builder_, kSampleRate);
    OH_AudioStreamBuilder_SetChannelCount(builder_, kChannels);
    OH_AudioStreamBuilder_SetSampleFormat(builder_, AUDIOSTREAM_SAMPLE_S16LE);
    OH_AudioStreamBuilder_SetEncodingType(builder_, AUDIOSTREAM_ENCODING_TYPE_RAW);
    OH_AudioStreamBuilder_SetRendererInfo(builder_, AUDIOSTREAM_USAGE_GAME);
    OH_AudioStreamBuilder_SetLatencyMode(builder_, AUDIOSTREAM_LATENCY_MODE_FAST);
    OH_AudioStreamBuilder_SetRendererWriteDataCallback(builder_, &HqOHAudioEngine::OnWriteData, this);

    res = OH_AudioStreamBuilder_GenerateRenderer(builder_, &renderer_);
    if (res != AUDIOSTREAM_SUCCESS || !renderer_) {
        hq_android_log_print(5, "HongQianAudio", "OHAudio generate renderer failed: %d", static_cast<int>(res));
        OH_AudioStreamBuilder_Destroy(builder_);
        builder_ = nullptr;
        return false;
    }

    res = OH_AudioRenderer_Start(renderer_);
    if (res != AUDIOSTREAM_SUCCESS) {
        hq_android_log_print(5, "HongQianAudio", "OHAudio start failed: %d", static_cast<int>(res));
        OH_AudioRenderer_Release(renderer_);
        renderer_ = nullptr;
        OH_AudioStreamBuilder_Destroy(builder_);
        builder_ = nullptr;
        return false;
    }

    OH_AudioStream_FastStatus fastStatus = AUDIOSTREAM_FASTSTATUS_NORMAL;
    if (OH_AudioRenderer_GetFastStatus(renderer_, &fastStatus) == AUDIOSTREAM_SUCCESS) {
        fastPath_.store(fastStatus == AUDIOSTREAM_FASTSTATUS_FAST, std::memory_order_release);
    } else {
        fastPath_.store(false, std::memory_order_release);
    }

    active_.store(true, std::memory_order_release);
    hq_android_log_print(
        4,
        "HongQianAudio",
        "OHAudio renderer started (48kHz S16LE, requested FAST, runtime fast=%d)",
        fastPath_.load() ? 1 : 0
    );
    return true;
}

void HqOHAudioEngine::Stop() {
    std::lock_guard<std::mutex> lock(lifecycleMutex_);
    active_.store(false, std::memory_order_release);
    if (renderer_) {
        OH_AudioRenderer_Stop(renderer_);
        OH_AudioRenderer_Release(renderer_);
        renderer_ = nullptr;
    }
    if (builder_) {
        OH_AudioStreamBuilder_Destroy(builder_);
        builder_ = nullptr;
    }
}

void HqOHAudioEngine::TriggerPing(float freqHz) {
    if (freqHz < 120.0f) {
        freqHz = 440.0f;
    } else if (freqHz > 2400.0f) {
        freqHz = 1760.0f;
    }
    // 40 ms crisp tactile sine burst at 48 kHz = 1920 frames; completely lock-free.
    constexpr int32_t kPingFrames = 1920;
    pingFreqHz_.store(freqHz, std::memory_order_relaxed);
    pingTotalSamples_.store(kPingFrames, std::memory_order_relaxed);
    pingTriggerNs_.store(NowSteadyNs(), std::memory_order_release);
    pingSamplesLeft_.store(kPingFrames, std::memory_order_release);
}

OH_AudioData_Callback_Result HqOHAudioEngine::OnWriteData(
    OH_AudioRenderer* /*renderer*/,
    void* userData,
    void* audioData,
    int32_t audioDataSize) {
    if (!userData || !audioData || audioDataSize <= 0) {
        return AUDIO_DATA_CALLBACK_RESULT_INVALID;
    }
    auto* self = static_cast<HqOHAudioEngine*>(userData);
    int32_t frameCount = audioDataSize / static_cast<int32_t>(sizeof(int16_t) * kChannels);
    return self->FillAudioBuffer(static_cast<int16_t*>(audioData), frameCount);
}

OH_AudioData_Callback_Result HqOHAudioEngine::FillAudioBuffer(int16_t* samples, int32_t frameCount) {
    callbackCount_.fetch_add(1, std::memory_order_relaxed);
    int32_t remaining = pingSamplesLeft_.load(std::memory_order_acquire);
    if (remaining <= 0) {
        std::memset(samples, 0, static_cast<size_t>(frameCount) * kChannels * sizeof(int16_t));
        return AUDIO_DATA_CALLBACK_RESULT_VALID;
    }

    int64_t triggerNs = pingTriggerNs_.exchange(0, std::memory_order_acq_rel);
    if (triggerNs > 0) {
        int64_t deltaUs = (NowSteadyNs() - triggerNs) / 1000;
        if (deltaUs >= 0 && deltaUs < 5000000) {
            lastDispatchUs_.store(deltaUs, std::memory_order_release);
        }
    }

    const int32_t total = pingTotalSamples_.load(std::memory_order_relaxed);
    const double freq = static_cast<double>(pingFreqHz_.load(std::memory_order_relaxed));
    const double phaseInc = kTwoPi * freq / static_cast<double>(kSampleRate);

    for (int32_t i = 0; i < frameCount; ++i) {
        int16_t sampleVal = 0;
        if (remaining > 0) {
            double env = static_cast<double>(remaining) / static_cast<double>(total > 0 ? total : 1);
            // Smooth attack/decay envelope to avoid pops
            double val = std::sin(phase_) * env * env * 12000.0;
            sampleVal = static_cast<int16_t>(val);
            phase_ += phaseInc;
            if (phase_ >= kTwoPi) {
                phase_ -= kTwoPi;
            }
            --remaining;
        }
        samples[i * 2] = sampleVal;
        samples[i * 2 + 1] = sampleVal;
    }
    pingSamplesLeft_.store(remaining, std::memory_order_release);
    return AUDIO_DATA_CALLBACK_RESULT_VALID;
}

HqAudioTelemetry HqOHAudioEngine::Snapshot() const {
    HqAudioTelemetry out;
    out.active = active_.load(std::memory_order_acquire);
    out.fastPath = fastPath_.load(std::memory_order_acquire);
    out.callbackCount = callbackCount_.load(std::memory_order_relaxed);
    out.lastDispatchUs = lastDispatchUs_.load(std::memory_order_relaxed);
    out.sampleRate = kSampleRate;
    return out;
}
"""


def render_native_bridge_cpp(package: str) -> str:
    return f"""// Auto-generated HarmonyOS Native Low-Latency Bridge (HongQian Route-A).
// Source Android package: {package}
//
// Directly binds EGL 1.4 + OpenGL ES 3.0 to ArkUI OH_NativeXComponent and
// dispatches native touch/mouse input + OHAudio FAST audio pings in C++ with
// zero container IPC overhead, recording microsecond-accurate latency percentiles.

#include <ace/xcomponent/native_interface_xcomponent.h>
#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <napi/native_api.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include "hq_bionic_shim.h"
#include "hq_ohaudio_engine.h"

namespace {{

int64_t NowSteadyNs() {{
    auto now = std::chrono::steady_clock::now().time_since_epoch();
    return std::chrono::duration_cast<std::chrono::nanoseconds>(now).count();
}}

constexpr const char* kVertexShaderSrc = R"(#version 300 es
precision mediump float;
out vec2 vUv;
void main() {{
    vec2 pos[4] = vec2[4](
        vec2(-1.0, -1.0),
        vec2( 1.0, -1.0),
        vec2(-1.0,  1.0),
        vec2( 1.0,  1.0)
    );
    vUv = pos[gl_VertexID] * 0.5 + 0.5;
    gl_Position = vec4(pos[gl_VertexID], 0.0, 1.0);
}}
)";

constexpr const char* kFragmentShaderSrc = R"(#version 300 es
precision mediump float;
in vec2 vUv;
uniform vec2 uTouch;
uniform float uPulse;
uniform float uAspect;
out vec4 fragColor;
void main() {{
    // Deep slate surface with 4 vertical low-latency rhythm/touch test lanes
    vec3 col = vec3(0.05, 0.11, 0.14);
    float laneEdge = abs(fract(vUv.x * 4.0) - 0.5);
    if (laneEdge > 0.488) {{
        col += vec3(0.06, 0.22, 0.18);
    }}
    // Judgment / trigger guide line near lower quarter
    float judgeLine = smoothstep(0.012, 0.0, abs(vUv.y - 0.22));
    col += vec3(0.10, 0.55, 0.40) * judgeLine;

    // Aspect-corrected luminous ring & crosshair at exact native C++ touch point
    vec2 d = vUv - vec2(uTouch.x, 1.0 - uTouch.y);
    d.x *= uAspect;
    float dist = length(d);
    float ringRadius = 0.06 + (1.0 - uPulse) * 0.08;
    float ring = smoothstep(0.022, 0.0, abs(dist - ringRadius)) * (0.45 + 0.55 * uPulse);
    float core = smoothstep(0.045, 0.0, dist) * (0.35 + 0.65 * uPulse);
    vec3 accent = mix(vec3(0.20, 0.85, 0.68), vec3(0.75, 0.96, 0.42), uPulse);
    col += accent * (ring + core);

    fragColor = vec4(col, 1.0);
}}
)";

struct NativeBridgeState {{
    std::mutex metricsMutex;
    // EGL / GLES3 state (owned strictly by XComponent callback thread)
    EGLDisplay eglDisplay = EGL_NO_DISPLAY;
    EGLConfig eglConfig = nullptr;
    EGLSurface eglSurface = EGL_NO_SURFACE;
    EGLContext eglContext = EGL_NO_CONTEXT;
    GLuint program = 0;
    GLint locTouch = -1;
    GLint locPulse = -1;
    GLint locAspect = -1;

    uint64_t width = 0;
    uint64_t height = 0;
    bool surfaceReady = false;
    bool eglReady = false;
    std::string glRenderer = "pending";

    float lastTouchX = 0.5f;
    float lastTouchY = 0.5f;
    float pulse = 0.25f;
    int64_t lastTouchEventNs = 0;

    int64_t touchCount = 0;
    int64_t frameCount = 0;
    int64_t lastTouchToRenderUs = 0;
    std::vector<int64_t> latencySamplesUs;
}};

NativeBridgeState& State() {{
    static NativeBridgeState s;
    return s;
}}

GLuint CompileShader(GLenum type, const char* src) {{
    GLuint shader = glCreateShader(type);
    if (!shader) {{
        return 0;
    }}
    glShaderSource(shader, 1, &src, nullptr);
    glCompileShader(shader);
    GLint ok = GL_FALSE;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {{
        glDeleteShader(shader);
        return 0;
    }}
    return shader;
}}

void DestroyEgl(NativeBridgeState& s) {{
    if (s.eglDisplay != EGL_NO_DISPLAY) {{
        eglMakeCurrent(s.eglDisplay, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (s.program) {{
            glDeleteProgram(s.program);
            s.program = 0;
        }}
        if (s.eglContext != EGL_NO_CONTEXT) {{
            eglDestroyContext(s.eglDisplay, s.eglContext);
            s.eglContext = EGL_NO_CONTEXT;
        }}
        if (s.eglSurface != EGL_NO_SURFACE) {{
            eglDestroySurface(s.eglDisplay, s.eglSurface);
            s.eglSurface = EGL_NO_SURFACE;
        }}
        eglTerminate(s.eglDisplay);
        s.eglDisplay = EGL_NO_DISPLAY;
    }}
    s.eglReady = false;
}}

bool InitEgl(NativeBridgeState& s, void* window) {{
    DestroyEgl(s);
    if (!window) {{
        return false;
    }}
    s.eglDisplay = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (s.eglDisplay == EGL_NO_DISPLAY) {{
        return false;
    }}
    EGLint major = 0;
    EGLint minor = 0;
    if (!eglInitialize(s.eglDisplay, &major, &minor)) {{
        DestroyEgl(s);
        return false;
    }}
    const EGLint configAttribs[] = {{
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT,
        EGL_RED_SIZE, 8,
        EGL_GREEN_SIZE, 8,
        EGL_BLUE_SIZE, 8,
        EGL_ALPHA_SIZE, 8,
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
        EGL_NONE
    }};
    EGLint numConfigs = 0;
    if (!eglChooseConfig(s.eglDisplay, configAttribs, &s.eglConfig, 1, &numConfigs) || numConfigs < 1) {{
        DestroyEgl(s);
        return false;
    }}
    s.eglSurface = eglCreateWindowSurface(
        s.eglDisplay,
        s.eglConfig,
        reinterpret_cast<EGLNativeWindowType>(window),
        nullptr
    );
    if (s.eglSurface == EGL_NO_SURFACE) {{
        DestroyEgl(s);
        return false;
    }}
    const EGLint ctxAttribs[] = {{
        EGL_CONTEXT_CLIENT_VERSION, 3,
        EGL_NONE
    }};
    s.eglContext = eglCreateContext(s.eglDisplay, s.eglConfig, EGL_NO_CONTEXT, ctxAttribs);
    if (s.eglContext == EGL_NO_CONTEXT) {{
        DestroyEgl(s);
        return false;
    }}
    if (!eglMakeCurrent(s.eglDisplay, s.eglSurface, s.eglSurface, s.eglContext)) {{
        DestroyEgl(s);
        return false;
    }}

    GLuint vs = CompileShader(GL_VERTEX_SHADER, kVertexShaderSrc);
    GLuint fs = CompileShader(GL_FRAGMENT_SHADER, kFragmentShaderSrc);
    if (vs && fs) {{
        s.program = glCreateProgram();
        glAttachShader(s.program, vs);
        glAttachShader(s.program, fs);
        glLinkProgram(s.program);
        GLint linked = GL_FALSE;
        glGetProgramiv(s.program, GL_LINK_STATUS, &linked);
        if (!linked) {{
            glDeleteProgram(s.program);
            s.program = 0;
        }}
        glDeleteShader(vs);
        glDeleteShader(fs);
    }}
    if (s.program) {{
        s.locTouch = glGetUniformLocation(s.program, "uTouch");
        s.locPulse = glGetUniformLocation(s.program, "uPulse");
        s.locAspect = glGetUniformLocation(s.program, "uAspect");
    }}

    const GLubyte* rendererStr = glGetString(GL_RENDERER);
    std::string rendererName = rendererStr ? reinterpret_cast<const char*>(rendererStr) : "GLES3-Unknown";
    {{
        std::lock_guard<std::mutex> lock(s.metricsMutex);
        s.glRenderer = rendererName;
    }}
    s.eglReady = true;
    hq_android_log_print(
        4,
        "HongQianNative",
        "XComponent EGL/GLES3 initialized (%s, %llux%llu)",
        rendererName.c_str(),
        static_cast<unsigned long long>(s.width),
        static_cast<unsigned long long>(s.height)
    );
    return true;
}}

void RenderFrame(NativeBridgeState& s) {{
    if (!s.eglReady || s.eglDisplay == EGL_NO_DISPLAY || s.eglSurface == EGL_NO_SURFACE) {{
        return;
    }}
    if (eglGetCurrentContext() != s.eglContext) {{
        if (!eglMakeCurrent(s.eglDisplay, s.eglSurface, s.eglSurface, s.eglContext)) {{
            return;
        }}
    }}
    GLsizei w = s.width > 0 ? static_cast<GLsizei>(s.width) : 320;
    GLsizei h = s.height > 0 ? static_cast<GLsizei>(s.height) : 240;
    glViewport(0, 0, w, h);
    if (s.program) {{
        glUseProgram(s.program);
        if (s.locTouch >= 0) {{
            glUniform2f(s.locTouch, s.lastTouchX, s.lastTouchY);
        }}
        if (s.locPulse >= 0) {{
            glUniform1f(s.locPulse, s.pulse);
        }}
        if (s.locAspect >= 0) {{
            float aspect = h > 0 ? (static_cast<float>(w) / static_cast<float>(h)) : 1.0f;
            glUniform1f(s.locAspect, aspect);
        }}
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    }} else {{
        glClearColor(0.05f, 0.14f + 0.35f * s.pulse, 0.18f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
    }}
    eglSwapBuffers(s.eglDisplay, s.eglSurface);

    std::lock_guard<std::mutex> lock(s.metricsMutex);
    s.frameCount += 1;
}}

void RecordTouchLatency(NativeBridgeState& s, int64_t elapsedUs) {{
    if (elapsedUs < 0) {{
        elapsedUs = 0;
    }}
    std::lock_guard<std::mutex> lock(s.metricsMutex);
    s.touchCount += 1;
    s.lastTouchToRenderUs = elapsedUs;
    if (s.latencySamplesUs.size() >= 128) {{
        s.latencySamplesUs.erase(s.latencySamplesUs.begin());
    }}
    s.latencySamplesUs.push_back(elapsedUs);
}}

void HandleDirectNativeInput(NativeBridgeState& s, float x, float y, bool isPress, int64_t tStartNs) {{
    float nx = (s.width > 0) ? std::clamp(x / static_cast<float>(s.width), 0.0f, 1.0f) : 0.5f;
    float ny = (s.height > 0) ? std::clamp(y / static_cast<float>(s.height), 0.0f, 1.0f) : 0.5f;
    s.lastTouchX = nx;
    s.lastTouchY = ny;
    s.pulse = isPress ? 1.0f : 0.65f;

    if (isPress) {{
        // Map horizontal lane (0..3) to clean pentatonic pitch for unmistakable native audio feedback
        static constexpr float kLaneFreqs[4] = {{523.25f, 659.25f, 783.99f, 1046.50f}};
        int lane = std::clamp(static_cast<int>(nx * 4.0f), 0, 3);
        HqOHAudioEngine::Instance().TriggerPing(kLaneFreqs[lane]);
    }}

    RenderFrame(s);
    int64_t elapsedUs = (NowSteadyNs() - tStartNs) / 1000;
    if (isPress) {{
        RecordTouchLatency(s, elapsedUs);
    }}
}}

void OnSurfaceCreatedCB(OH_NativeXComponent* component, void* window) {{
    auto& s = State();
    uint64_t w = 0;
    uint64_t h = 0;
    if (OH_NativeXComponent_GetXComponentSize(component, window, &w, &h) == OH_NATIVEXCOMPONENT_RESULT_SUCCESS) {{
        s.width = w;
        s.height = h;
    }}
    HqOHAudioEngine::Instance().Start();
    InitEgl(s, window);
    {{
        std::lock_guard<std::mutex> lock(s.metricsMutex);
        s.surfaceReady = true;
    }}
    s.pulse = 0.45f;
    RenderFrame(s);
}}

void OnSurfaceChangedCB(OH_NativeXComponent* component, void* window) {{
    auto& s = State();
    uint64_t w = 0;
    uint64_t h = 0;
    if (OH_NativeXComponent_GetXComponentSize(component, window, &w, &h) == OH_NATIVEXCOMPONENT_RESULT_SUCCESS) {{
        s.width = w;
        s.height = h;
    }}
    RenderFrame(s);
}}

void OnSurfaceDestroyedCB(OH_NativeXComponent* /*component*/, void* /*window*/) {{
    auto& s = State();
    DestroyEgl(s);
    HqOHAudioEngine::Instance().Stop();
    std::lock_guard<std::mutex> lock(s.metricsMutex);
    s.surfaceReady = false;
}}

void DispatchTouchEventCB(OH_NativeXComponent* component, void* window) {{
    int64_t tStartNs = NowSteadyNs();
    auto& s = State();
    OH_NativeXComponent_TouchEvent touchEvent{{}};
    if (OH_NativeXComponent_GetTouchEvent(component, window, &touchEvent) != OH_NATIVEXCOMPONENT_RESULT_SUCCESS) {{
        return;
    }}
    s.lastTouchEventNs = tStartNs;
    if (touchEvent.type == OH_NATIVEXCOMPONENT_DOWN) {{
        HandleDirectNativeInput(s, touchEvent.x, touchEvent.y, true, tStartNs);
    }} else if (touchEvent.type == OH_NATIVEXCOMPONENT_MOVE) {{
        HandleDirectNativeInput(s, touchEvent.x, touchEvent.y, false, tStartNs);
    }}
}}

void DispatchMouseEventCB(OH_NativeXComponent* component, void* window) {{
    int64_t tStartNs = NowSteadyNs();
    auto& s = State();
    // Avoid double counting if touch and mouse callbacks fire for the same emulator click.
    if (tStartNs - s.lastTouchEventNs < 15000000LL) {{
        return;
    }}
    OH_NativeXComponent_MouseEvent mouseEvent{{}};
    if (OH_NativeXComponent_GetMouseEvent(component, window, &mouseEvent) != OH_NATIVEXCOMPONENT_RESULT_SUCCESS) {{
        return;
    }}
    if (mouseEvent.action == OH_NATIVEXCOMPONENT_MOUSE_PRESS) {{
        HandleDirectNativeInput(s, mouseEvent.x, mouseEvent.y, true, tStartNs);
    }}
}}

void DispatchHoverEventCB(OH_NativeXComponent* /*component*/, bool /*isHover*/) {{}}

OH_NativeXComponent_Callback g_xcCallbacks = {{
    .OnSurfaceCreated = OnSurfaceCreatedCB,
    .OnSurfaceChanged = OnSurfaceChangedCB,
    .OnSurfaceDestroyed = OnSurfaceDestroyedCB,
    .DispatchTouchEvent = DispatchTouchEventCB,
}};

OH_NativeXComponent_MouseEvent_Callback g_mouseCallbacks = {{
    .DispatchMouseEvent = DispatchMouseEventCB,
    .DispatchHoverEvent = DispatchHoverEventCB,
}};

void SetInt64Prop(napi_env env, napi_value obj, const char* key, int64_t val) {{
    napi_value v = nullptr;
    napi_create_int64(env, val, &v);
    napi_set_named_property(env, obj, key, v);
}}

void SetBoolProp(napi_env env, napi_value obj, const char* key, bool val) {{
    napi_value v = nullptr;
    napi_get_boolean(env, val, &v);
    napi_set_named_property(env, obj, key, v);
}}

void SetStrProp(napi_env env, napi_value obj, const char* key, const std::string& val) {{
    napi_value v = nullptr;
    napi_create_string_utf8(env, val.c_str(), val.size(), &v);
    napi_set_named_property(env, obj, key, v);
}}

napi_value GetNativeMetrics(napi_env env, napi_callback_info /*info*/) {{
    auto& s = State();
    int64_t touchCount = 0;
    int64_t frameCount = 0;
    int64_t lastUs = 0;
    int64_t p50Us = 0;
    int64_t p95Us = 0;
    int64_t maxUs = 0;
    bool surfaceReady = false;
    bool eglReady = false;
    uint64_t width = 0;
    uint64_t height = 0;
    std::string glRenderer;

    {{
        std::lock_guard<std::mutex> lock(s.metricsMutex);
        touchCount = s.touchCount;
        frameCount = s.frameCount;
        lastUs = s.lastTouchToRenderUs;
        surfaceReady = s.surfaceReady;
        eglReady = s.eglReady;
        width = s.width;
        height = s.height;
        glRenderer = s.glRenderer;
        if (!s.latencySamplesUs.empty()) {{
            std::vector<int64_t> sorted = s.latencySamplesUs;
            std::sort(sorted.begin(), sorted.end());
            p50Us = sorted[sorted.size() / 2];
            size_t p95Idx = (sorted.size() * 95) / 100;
            if (p95Idx >= sorted.size()) {{
                p95Idx = sorted.size() - 1;
            }}
            p95Us = sorted[p95Idx];
            maxUs = sorted.back();
        }}
    }}

    HqAudioTelemetry audio = HqOHAudioEngine::Instance().Snapshot();

    napi_value obj = nullptr;
    napi_create_object(env, &obj);
    SetInt64Prop(env, obj, "touchCount", touchCount);
    SetInt64Prop(env, obj, "frameCount", frameCount);
    SetInt64Prop(env, obj, "lastTouchToRenderUs", lastUs);
    SetInt64Prop(env, obj, "p50TouchToRenderUs", p50Us);
    SetInt64Prop(env, obj, "p95TouchToRenderUs", p95Us);
    SetInt64Prop(env, obj, "maxTouchToRenderUs", maxUs);
    SetBoolProp(env, obj, "audioActive", audio.active);
    SetBoolProp(env, obj, "audioFastPath", audio.fastPath);
    SetInt64Prop(env, obj, "audioCallbackCount", audio.callbackCount);
    SetInt64Prop(env, obj, "audioLatencyUs", audio.lastDispatchUs);
    SetBoolProp(env, obj, "surfaceReady", surfaceReady);
    SetBoolProp(env, obj, "eglReady", eglReady);
    SetInt64Prop(env, obj, "surfaceWidth", static_cast<int64_t>(width));
    SetInt64Prop(env, obj, "surfaceHeight", static_cast<int64_t>(height));
    SetStrProp(env, obj, "glRenderer", glRenderer);
    SetStrProp(env, obj, "abiArch", hq_shim_abi_arch());
    SetInt64Prop(env, obj, "detectedAbiSymbols", hq_shim_detected_abi_symbol_count());
    SetInt64Prop(env, obj, "compiledShimAdapters", hq_shim_compiled_adapter_count());
    SetInt64Prop(env, obj, "nativeTid", hq_pthread_gettid());
    return obj;
}}

napi_value TriggerAudioPing(napi_env env, napi_callback_info info) {{
    size_t argc = 1;
    napi_value argv[1] = {{nullptr}};
    napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
    double freq = 880.0;
    if (argc >= 1 && argv[0] != nullptr) {{
        napi_get_value_double(env, argv[0], &freq);
    }}
    HqOHAudioEngine::Instance().Start();
    HqOHAudioEngine::Instance().TriggerPing(static_cast<float>(freq));
    hq_android_log_print(4, "HongQianNative", "OHAudio FAST ping triggered at %.1f Hz (tid=%lld)",
                         freq, static_cast<long long>(hq_pthread_gettid()));
    napi_value ret = nullptr;
    napi_create_int64(env, 1, &ret);
    return ret;
}}

napi_value ResetNativeMetrics(napi_env env, napi_callback_info /*info*/) {{
    auto& s = State();
    {{
        std::lock_guard<std::mutex> lock(s.metricsMutex);
        s.touchCount = 0;
        s.lastTouchToRenderUs = 0;
        s.latencySamplesUs.clear();
    }}
    napi_value undef = nullptr;
    napi_get_undefined(env, &undef);
    return undef;
}}

napi_value Init(napi_env env, napi_value exports) {{
    napi_property_descriptor desc[] = {{
        {{"getNativeMetrics", nullptr, GetNativeMetrics, nullptr, nullptr, nullptr, napi_default, nullptr}},
        {{"triggerAudioPing", nullptr, TriggerAudioPing, nullptr, nullptr, nullptr, napi_default, nullptr}},
        {{"resetNativeMetrics", nullptr, ResetNativeMetrics, nullptr, nullptr, nullptr, napi_default, nullptr}},
    }};
    napi_define_properties(env, exports, sizeof(desc) / sizeof(desc[0]), desc);

    // When loaded by ArkUI XComponent(libraryname: 'hq_native_bridge'), bind native surface & touch callbacks.
    napi_value exportInstance = nullptr;
    if (napi_get_named_property(env, exports, OH_NATIVE_XCOMPONENT_OBJ, &exportInstance) == napi_ok &&
        exportInstance != nullptr) {{
        OH_NativeXComponent* nativeXComponent = nullptr;
        if (napi_unwrap(env, exportInstance, reinterpret_cast<void**>(&nativeXComponent)) == napi_ok &&
            nativeXComponent != nullptr) {{
            OH_NativeXComponent_RegisterCallback(nativeXComponent, &g_xcCallbacks);
            OH_NativeXComponent_RegisterMouseEventCallback(nativeXComponent, &g_mouseCallbacks);
            hq_android_log_print(4, "HongQianNative", "OH_NativeXComponent callbacks registered");
        }}
    }}
    return exports;
}}

static napi_module g_hqNativeBridgeModule = {{
    .nm_version = 1,
    .nm_flags = 0,
    .nm_filename = nullptr,
    .nm_register_func = Init,
    .nm_modname = "hq_native_bridge",
    .nm_priv = nullptr,
    .reserved = {{0}},
}};

}} // namespace

extern "C" __attribute__((constructor)) void RegisterHqNativeBridgeModule(void) {{
    napi_module_register(&g_hqNativeBridgeModule);
}}
"""


def render_napi_types_dts() -> str:
    return """export interface NativeMetricsSnapshot {
  touchCount: number;
  frameCount: number;
  lastTouchToRenderUs: number;
  p50TouchToRenderUs: number;
  p95TouchToRenderUs: number;
  maxTouchToRenderUs: number;
  audioActive: boolean;
  audioFastPath: boolean;
  audioCallbackCount: number;
  audioLatencyUs: number;
  surfaceReady: boolean;
  eglReady: boolean;
  surfaceWidth: number;
  surfaceHeight: number;
  glRenderer: string;
  abiArch: string;
  detectedAbiSymbols: number;
  compiledShimAdapters: number;
  nativeTid: number;
}

export const getNativeMetrics: () => NativeMetricsSnapshot;
export const triggerAudioPing: (freqHz: number) => number;
export const resetNativeMetrics: () => void;
"""


def render_napi_types_oh_package() -> dict[str, Any]:
    return {
        "name": "libhq_native_bridge.so",
        "types": "./index.d.ts",
        "version": "1.0.0",
        "description": "HongQian Native XComponent + GLES3 + OHAudio FAST + Bionic Shim NAPI module",
    }


def render_entry_build_profile(*, enable_native: bool) -> dict[str, Any]:
    build_option: dict[str, Any] = {}
    if enable_native:
        build_option["externalNativeOptions"] = {
            "path": "./src/main/cpp/CMakeLists.txt",
            "arguments": "",
            "cppFlags": "",
            "abiFilters": ["arm64-v8a", "x86_64"],
        }
    return {
        "apiType": "stageMode",
        "buildOption": build_option,
        "targets": [{"name": "default"}],
    }


def render_entry_oh_package(*, enable_native: bool) -> dict[str, Any]:
    deps: dict[str, str] = {}
    if enable_native:
        deps["libhq_native_bridge.so"] = "file:./src/main/cpp/types/libhq_native_bridge"
    return {
        "name": "entry",
        "version": "0.1.0",
        "description": "HongQian Hybrid + Native NDK Bridge entry",
        "dependencies": deps,
    }
