// afterglow-tap: the Mac EQ. Takes the system's sound with a Core Audio process tap, filters it, and plays it.
// stdin:  "eq <preamp> <width> <n> (<low|high|peak> <hz> <q> <dB>)*n"  or  "vol <0-100>".   End of input = quit.
// stdout: the music before the EQ, mono 16-bit, for measuring songs.   stderr: one JSON status line at a time.
//
// The original sound is only muted once real music has come through the tap. Without permission macOS supplies
// silence, and muting then would leave the person with no sound at all. If this process ends, macOS unmutes by itself.
#import <AudioToolbox/AudioToolbox.h>
#import <CoreAudio/AudioHardwareTapping.h>
#import <CoreAudio/CATapDescription.h>
#import <CoreAudio/CoreAudio.h>
#import <Foundation/Foundation.h>
#include <atomic>
#include <cmath>
#include <mutex>
#include <poll.h>
#include <sstream>
#include <string>
#include <unistd.h>
#include <vector>

static const int MAXS = 16;
struct Coef { double b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0; };
struct Section { int kind; double f, q, g; };       // kind: 0 low shelf, 1 high shelf, 2 peak
struct Setting { double pre = 1, width = 1; std::vector<Section> s; };
struct Plan { double pre = 1, same = 1, cross = 0; Coef c[MAXS]; };

static Coef design(const Section &s, double rate) {
    Coef c;
    if (std::fabs(s.g) < 0.01 || s.f > 0.45 * rate) return c;
    double a = std::pow(10, s.g / 40), w = 2 * M_PI * s.f / rate, cs = std::cos(w), al = std::sin(w) / (2 * s.q);
    double b0, b1, b2, a0, a1, a2;
    if (s.kind == 2) {
        b0 = 1 + al * a; b1 = -2 * cs; b2 = 1 - al * a; a0 = 1 + al / a; a1 = -2 * cs; a2 = 1 - al / a;
    } else {
        double d = s.kind == 0 ? 1 : -1, k = 2 * std::sqrt(a) * al;
        b0 = a * ((a + 1) - d * (a - 1) * cs + k); b1 = d * 2 * a * ((a - 1) - d * (a + 1) * cs); b2 = a * ((a + 1) - d * (a - 1) * cs - k);
        a0 = (a + 1) + d * (a - 1) * cs + k; a1 = -d * 2 * ((a - 1) + d * (a + 1) * cs); a2 = (a + 1) + d * (a - 1) * cs - k;
    }
    c.b0 = b0 / a0; c.b1 = b1 / a0; c.b2 = b2 / a0; c.a1 = a1 / a0; c.a2 = a2 / a0;
    return c;
}

// ---- state shared with the audio thread (which never waits, allocates or logs) ----
static std::mutex planLock;
static Plan target, now_;
static bool snap = true;                            // jump to the target instead of gliding, on a fresh start
static double z1[MAXS][2], z2[MAXS][2];
static std::atomic<bool> live{false}, heard{false};
static std::atomic<uint64_t> calls{0}, loudAt{0};
static const uint32_t RING = 1 << 17;
static int16_t ring[RING];
static std::atomic<uint32_t> wr{0}, rd{0};
static int skip_ = 1, skipN = 0;
static double skipSum = 0;

static inline void glide(double &x, double to, double k) { x += k * (to - x); }

static OSStatus io(AudioObjectID, const AudioTimeStamp *, const AudioBufferList *in, const AudioTimeStamp *,
                   AudioBufferList *out, const AudioTimeStamp *, void *) {
    calls.fetch_add(1, std::memory_order_relaxed);
    for (UInt32 i = 0; i < out->mNumberBuffers; i++)
        if (out->mBuffers[i].mData) memset(out->mBuffers[i].mData, 0, out->mBuffers[i].mDataByteSize);
    if (!in || !in->mNumberBuffers) return noErr;
    const AudioBuffer &src = in->mBuffers[in->mNumberBuffers - 1];      // the tap comes after the device's own inputs
    if (!src.mData || !src.mNumberChannels) return noErr;
    const float *x = (const float *)src.mData;
    const UInt32 ch = src.mNumberChannels, n = src.mDataByteSize / (4 * ch);

    if (planLock.try_lock()) {
        double k = snap ? 1 : 0.25; snap = false;   // glide, so dragging a slider doesn't click
        glide(now_.pre, target.pre, k); glide(now_.same, target.same, k); glide(now_.cross, target.cross, k);
        for (int s = 0; s < MAXS; s++) {
            glide(now_.c[s].b0, target.c[s].b0, k); glide(now_.c[s].b1, target.c[s].b1, k); glide(now_.c[s].b2, target.c[s].b2, k);
            glide(now_.c[s].a1, target.c[s].a1, k); glide(now_.c[s].a2, target.c[s].a2, k);
        }
        planLock.unlock();
    }
    const bool play = live.load(std::memory_order_relaxed);
    float *dst[2] = {nullptr, nullptr}; UInt32 step[2] = {1, 1}, room[2] = {0, 0}; int found = 0;
    for (UInt32 b = 0; b < out->mNumberBuffers && found < 2; b++)
        for (UInt32 c = 0; c < out->mBuffers[b].mNumberChannels && found < 2; c++) {
            if (!out->mBuffers[b].mData) continue;
            dst[found] = (float *)out->mBuffers[b].mData + c; step[found] = out->mBuffers[b].mNumberChannels;
            room[found++] = out->mBuffers[b].mDataByteSize / (4 * out->mBuffers[b].mNumberChannels);
        }
    uint32_t w = wr.load(std::memory_order_relaxed), r = rd.load(std::memory_order_acquire);
    float peak = 0;
    for (UInt32 i = 0; i < n; i++) {
        double v[2] = {x[i * ch], ch > 1 ? x[i * ch + 1] : x[i * ch]};
        peak = std::fmax(peak, std::fmax(std::fabs((float)v[0]), std::fabs((float)v[1])));
        skipSum += (v[0] + v[1]) / 2;
        if (++skipN >= skip_) {
            double m = skipSum / skipN; skipSum = 0; skipN = 0;
            if (w - r < RING) ring[w++ % RING] = (int16_t)(std::fmax(-1, std::fmin(1, m)) * 32767);
        }
        if (!play) continue;
        for (int c = 0; c < 2; c++) {
            double y = v[c] * now_.pre;
            for (int s = 0; s < MAXS; s++) {
                const Coef &k = now_.c[s];
                double o = k.b0 * y + z1[s][c];
                z1[s][c] = k.b1 * y - k.a1 * o + z2[s][c];
                z2[s][c] = k.b2 * y - k.a2 * o;
                y = o;
            }
            v[c] = y;
        }
        double L = now_.same * v[0] + now_.cross * v[1], R = now_.same * v[1] + now_.cross * v[0];
        if (found == 1) { if (i < room[0]) dst[0][i * step[0]] = (float)((L + R) / 2); }
        else if (found == 2) { if (i < room[0]) dst[0][i * step[0]] = (float)L; if (i < room[1]) dst[1][i * step[1]] = (float)R; }
    }
    for (int s = 0; s < MAXS; s++) for (int c = 0; c < 2; c++)          // keep silence from turning into tiny slow numbers
        { if (std::fabs(z1[s][c]) < 1e-20) z1[s][c] = 0; if (std::fabs(z2[s][c]) < 1e-20) z2[s][c] = 0; }
    wr.store(w, std::memory_order_release);
    if (peak > 1e-5f) { heard = true; loudAt = calls.load(); }
    return noErr;
}

// ---- small Core Audio helpers ----
static AudioObjectPropertyAddress at(AudioObjectPropertySelector s, AudioObjectPropertyScope sc = kAudioObjectPropertyScopeGlobal) {
    return {s, sc, kAudioObjectPropertyElementMain};
}
template <class T> static bool get(AudioObjectID o, AudioObjectPropertySelector s, T &v, AudioObjectPropertyScope sc = kAudioObjectPropertyScopeGlobal) {
    auto a = at(s, sc); UInt32 n = sizeof(T);
    return AudioObjectGetPropertyData(o, &a, 0, nullptr, &n, &v) == noErr;
}
static NSString *text(AudioObjectID o, AudioObjectPropertySelector s) {
    CFStringRef c = nullptr;
    return get(o, s, c) && c ? (NSString *)CFBridgingRelease(c) : @"";
}
static std::vector<AudioObjectID> list(AudioObjectID o, AudioObjectPropertySelector s, AudioObjectPropertyScope sc = kAudioObjectPropertyScopeGlobal) {
    auto a = at(s, sc); UInt32 n = 0;
    if (AudioObjectGetPropertyDataSize(o, &a, 0, nullptr, &n) || !n) return {};
    std::vector<AudioObjectID> v(n / sizeof(AudioObjectID));
    if (AudioObjectGetPropertyData(o, &a, 0, nullptr, &n, v.data())) return {};
    v.resize(n / sizeof(AudioObjectID));
    return v;
}
static AudioObjectID me() {
    auto a = at(kAudioHardwarePropertyTranslatePIDToProcessObject); pid_t p = getpid(); AudioObjectID o = 0; UInt32 n = sizeof o;
    return AudioObjectGetPropertyData(kAudioObjectSystemObject, &a, sizeof p, &p, &n, &o) == noErr ? o : 0;
}
static bool othersPlaying() {
    AudioObjectID self = me();
    for (AudioObjectID p : list(kAudioObjectSystemObject, kAudioHardwarePropertyProcessObjectList)) {
        UInt32 on = 0;
        if (p != self && get(p, kAudioProcessPropertyIsRunningOutput, on) && on) return true;
    }
    return false;
}
static AudioObjectID output() { AudioObjectID d = 0; get(kAudioObjectSystemObject, kAudioHardwarePropertyDefaultOutputDevice, d); return d; }

// ---- the tap ----
static UInt32 frames_();
static AudioObjectID tap = 0, agg = 0, dev = 0;
static AudioDeviceIOProcID proc = nullptr;
static double rate = 0, devRate = 0;
static Setting setting;

static void apply(bool jump) {
    std::lock_guard<std::mutex> g(planLock);
    Plan p; p.pre = setting.pre; p.same = (1 + setting.width) / 2; p.cross = (1 - setting.width) / 2;
    for (size_t i = 0; i < setting.s.size() && i < (size_t)MAXS; i++) p.c[i] = design(setting.s[i], rate);
    target = p;
    if (jump) snap = true;
}

static void closeTap() {
    if (agg && proc) { AudioDeviceStop(agg, proc); AudioDeviceDestroyIOProcID(agg, proc); }
    if (agg) AudioHardwareDestroyAggregateDevice(agg);
    if (tap) AudioHardwareDestroyProcessTap(tap);
    agg = tap = 0; proc = nullptr; live = false;
}

static std::string openTap(bool mute) {
    closeTap();
    dev = output();
    if (!dev) return "no output";
    get(dev, kAudioDevicePropertyNominalSampleRate, devRate);
    AudioObjectID self = me();
    if (!self) return "can't identify this process";        // without this we would hear, and repeat, ourselves
    CATapDescription *d = [[CATapDescription alloc] initStereoGlobalTapButExcludeProcesses:@[ @(self) ]];
    d.name = @"Afterglow"; d.privateTap = YES; d.muteBehavior = mute ? CATapMutedWhenTapped : CATapUnmuted;
    OSStatus e = AudioHardwareCreateProcessTap(d, &tap);
    if (e || !tap) return "tap " + std::to_string(e);
    NSString *uid = text(dev, kAudioDevicePropertyDeviceUID);
    NSDictionary *a = @{
        @(kAudioAggregateDeviceNameKey) : @"Afterglow", @(kAudioAggregateDeviceUIDKey) : NSUUID.UUID.UUIDString,
        @(kAudioAggregateDeviceMainSubDeviceKey) : uid, @(kAudioAggregateDeviceIsPrivateKey) : @YES,
        @(kAudioAggregateDeviceIsStackedKey) : @NO, @(kAudioAggregateDeviceTapAutoStartKey) : @YES,
        @(kAudioAggregateDeviceSubDeviceListKey) : @[ @{@(kAudioSubDeviceUIDKey) : uid} ],
        @(kAudioAggregateDeviceTapListKey) : @[ @{@(kAudioSubTapUIDKey) : d.UUID.UUIDString, @(kAudioSubTapDriftCompensationKey) : @YES} ],
    };
    e = AudioHardwareCreateAggregateDevice((__bridge CFDictionaryRef)a, &agg);
    if (e || !agg) { closeTap(); return "device " + std::to_string(e); }
    std::vector<AudioObjectID> ins;
    for (int i = 0; i < 40 && (ins = list(agg, kAudioDevicePropertyStreams, kAudioObjectPropertyScopeInput)).empty(); i++) usleep(50000);
    if (ins.empty()) { closeTap(); return "the tap has no sound stream"; }
    if (!get(agg, kAudioDevicePropertyNominalSampleRate, rate) || rate < 8000) rate = devRate > 0 ? devRate : 48000;
    AudioStreamBasicDescription f{};
    get(ins.back(), kAudioStreamPropertyVirtualFormat, f);
    if (f.mFormatID != kAudioFormatLinearPCM || !(f.mFormatFlags & kAudioFormatFlagIsFloat) || f.mBitsPerChannel != 32) { closeTap(); return "unexpected sound format"; }
    e = AudioDeviceCreateIOProcID(agg, io, nullptr, &proc);
    if (e || !proc) { closeTap(); return "start " + std::to_string(e); }
    if (ins.size() > 1) {       // the output may also have a microphone: leave it closed
        size_t n = offsetof(AudioHardwareIOProcStreamUsage, mStreamIsOn) + ins.size() * sizeof(UInt32);
        auto *u = (AudioHardwareIOProcStreamUsage *)calloc(1, n);
        u->mIOProc = (void *)proc; u->mNumberStreams = (UInt32)ins.size(); u->mStreamIsOn[ins.size() - 1] = 1;
        auto p = at(kAudioDevicePropertyIOProcStreamUsage, kAudioObjectPropertyScopeInput);
        e = AudioObjectSetPropertyData(agg, &p, 0, nullptr, (UInt32)n, u);
        free(u);
        if (e) { closeTap(); return "couldn't leave the microphone closed " + std::to_string(e); }
    }
    UInt32 frames = getenv("AFTERGLOW_FRAMES") ? atoi(getenv("AFTERGLOW_FRAMES")) : 1024;    // about 21 ms: rides out a busy moment
    auto fr = at(kAudioDevicePropertyBufferFrameSize);
    AudioObjectSetPropertyData(agg, &fr, 0, nullptr, sizeof frames, &frames);
    memset(z1, 0, sizeof z1); memset(z2, 0, sizeof z2);
    skip_ = std::max(1, (int)(rate / 44100)); skipN = 0; skipSum = 0;
    apply(true);
    live = mute;
    e = AudioDeviceStart(agg, proc);
    if (e) { closeTap(); return "start " + std::to_string(e); }
    return "";
}

static UInt32 frames_() { UInt32 n = 0; if (agg) get(agg, kAudioDevicePropertyBufferFrameSize, n); return n; }

static void command(const std::string &line) {
    std::istringstream s(line); std::string what; s >> what;
    if (what == "eq") {
        Setting v; int n = 0; s >> v.pre >> v.width >> n;
        for (int i = 0; i < n && i < MAXS; i++) {
            std::string k; Section x{}; s >> k >> x.f >> x.q >> x.g;
            x.kind = k == "low" ? 0 : k == "high" ? 1 : 2; v.s.push_back(x);
        }
        if (!s.fail()) { setting = v; apply(false); }
    } else if (what == "vol") {
        float v = 0; s >> v; v = std::fmax(0, std::fmin(100, v)) / 100;
        auto a = at(kAudioHardwareServiceDeviceProperty_VirtualMainVolume, kAudioObjectPropertyScopeOutput);
        AudioObjectSetPropertyData(output(), &a, 0, nullptr, sizeof v, &v);
    }
}

int main() {
    signal(SIGPIPE, SIG_IGN);
    CFRunLoopRef none = nullptr; auto rl = at(kAudioHardwarePropertyRunLoop);   // let Core Audio use its own thread
    AudioObjectSetPropertyData(kAudioObjectSystemObject, &rl, 0, nullptr, sizeof none, &none);
    enum { Idle, Probe, Live } st = Idle;
    std::string err, inbuf; uint64_t lastCalls = 0; double quiet = 0, stuck = 0, wait = 0, said = 0; bool proven = false;
    std::vector<int16_t> chunk;
    const double tick = 0.05;
    for (;;) @autoreleasepool {
        pollfd p{0, POLLIN, 0};
        if (poll(&p, 1, (int)(tick * 1000)) > 0) {
            char b[4096]; ssize_t n = read(0, b, sizeof b);
            if (n <= 0) { closeTap(); return 0; }
            inbuf.append(b, n);
            for (size_t e; (e = inbuf.find('\n')) != std::string::npos; inbuf.erase(0, e + 1)) command(inbuf.substr(0, e));
        }
        static double last = CFAbsoluteTimeGetCurrent();
        double t = CFAbsoluteTimeGetCurrent(), dt = std::fmax(0, std::fmin(1, t - last)); last = t;

        uint32_t r = rd.load(), w = wr.load(std::memory_order_acquire); chunk.clear();
        for (; r != w; r++) chunk.push_back(ring[r % RING]);
        rd.store(r, std::memory_order_release);
        for (size_t o = 0; o < chunk.size() * 2;) {
            ssize_t n = write(1, (char *)chunk.data() + o, chunk.size() * 2 - o);
            if (n <= 0) { closeTap(); return 0; }
            o += n;
        }

        wait -= dt;
        bool others = othersPlaying();
        if (st == Idle) {
            if (others && wait <= 0) {
                heard = false; err = openTap(proven);
                if (err.empty()) { st = proven ? Live : Probe; quiet = stuck = 0; lastCalls = calls; } else wait = 3;
            }
        } else {
            double nowRate = 0; get(output(), kAudioDevicePropertyNominalSampleRate, nowRate);
            stuck = calls == lastCalls ? stuck + dt : 0; lastCalls = calls;
            quiet = others ? 0 : quiet + dt;
            // idle when nothing plays: an open audio device keeps the Mac awake
            if (output() != dev || nowRate != devRate) { closeTap(); st = Idle; wait = 0.3; }
            else if (stuck > 2) { closeTap(); st = Idle; wait = 2; err = "sound stopped arriving"; }
            else if (quiet > 10) { closeTap(); st = Idle; wait = 0; }
            else if (st == Probe && heard) { proven = true; closeTap(); st = Idle; wait = 0; }   // reopens at once, muting the original
        }
        said -= dt;
        if (said <= 0) {
            said = 0.5; AudioObjectID o = output(); Float32 v = -1; UInt32 kind = 0; double hz = 0;
            get(o, kAudioHardwareServiceDeviceProperty_VirtualMainVolume, v, kAudioObjectPropertyScopeOutput);
            get(o, kAudioDevicePropertyTransportType, kind); get(o, kAudioDevicePropertyNominalSampleRate, hz);
            bool bt = kind == kAudioDeviceTransportTypeBluetooth || kind == kAudioDeviceTransportTypeBluetoothLE;
            NSDictionary *j = @{@"state" : st == Live ? @"live" : st == Probe ? @"probe" : @"idle", @"name" : text(o, kAudioObjectPropertyName),
                @"uid" : text(o, kAudioDevicePropertyDeviceUID), @"volume" : v < 0 ? (id)NSNull.null : @((int)std::lround(v * 100)),
                @"rate" : @(rate / skip_), @"hz" : @(hz), @"bluetooth" : @(bt), @"others" : @(others), @"proven" : @(proven),
                @"error" : @(err.c_str()), @"frames" : @(frames_())};
            NSMutableData *d = [[NSJSONSerialization dataWithJSONObject:j options:0 error:nil] mutableCopy];
            [d appendBytes:"\n" length:1];
            write(2, d.bytes, d.length);
        }
    }
}
