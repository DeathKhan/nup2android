// The same entry library supports ordinary bundled APKs and shared ports.
// Shared ports use this NativeActivity entry point before the game starts.
#define adrenotools_open_libvulkan nx2a_open_vulkan
#include "../third_party/libadrenotools/src/driver.cpp"
#undef adrenotools_open_libvulkan
#include <android/native_activity.h>
#include <cstring>
#include <mutex>

namespace {
constexpr char package[] = "org.nx2a.turnip";
constexpr char driver[] = "libvulkan_freedreno.so";
std::once_flag selection;
std::string shared_dir;
bool shared_port = false;

// Only Android's package manager supplies the directory. Never accept a
// library directory from a game's writable profile or from shared storage.
std::string signed_directory(ANativeActivity *a) {
    JNIEnv *e = a->env;
    auto ctx = e->GetObjectClass(a->clazz);
    if (!ctx) return {};
    auto pmid = e->GetMethodID(ctx, "getPackageManager", "()Landroid/content/pm/PackageManager;");
    if (!pmid) return {};
    auto pm = e->CallObjectMethod(a->clazz, pmid);
    if (e->ExceptionCheck() || !pm) return {};
    auto cls = e->GetObjectClass(pm);
    if (!cls) return {};
    auto info = e->GetMethodID(cls, "getApplicationInfo", "(Ljava/lang/String;I)Landroid/content/pm/ApplicationInfo;");
    if (!info) return {};
    auto check = e->GetMethodID(cls, "checkSignatures", "(Ljava/lang/String;Ljava/lang/String;)I");
    if (!check) return {};
    auto name = e->GetMethodID(ctx, "getPackageName", "()Ljava/lang/String;");
    if (!name) return {};
    auto own = e->CallObjectMethod(a->clazz, name);
    if (e->ExceptionCheck() || !own) return {};
    auto pkg = e->NewStringUTF(package);
    if (!pkg) return {};
    auto app = e->CallObjectMethod(pm, info, pkg, 0);
    if (e->ExceptionCheck() || !app) return {};
    jint match = e->CallIntMethod(pm, check, own, pkg);
    if (e->ExceptionCheck() || match != 0) return {};
    auto ac = e->GetObjectClass(app);
    if (!ac) return {};
    auto field = e->GetFieldID(ac, "nativeLibraryDir", "Ljava/lang/String;");
    if (!field) return {};
    auto path = static_cast<jstring>(e->GetObjectField(app, field));
    if (e->ExceptionCheck() || !path) return {};
    auto chars = e->GetStringUTFChars(path, nullptr);
    if (!chars) return {};
    std::string dir(chars);
    e->ReleaseStringUTFChars(path, chars);
    if (dir.empty() || dir.front() != '/') return {};
    return dir + "/";
}
}

extern "C" void ANativeActivity_onCreate(ANativeActivity *a, void *state, size_t len) {
    std::call_once(selection, [a] {
        shared_port = true;
        shared_dir = signed_directory(a);
        if (a->env->ExceptionCheck()) a->env->ExceptionClear();
    });
    void *host = dlopen("libdmhost.so", RTLD_NOW | RTLD_LOCAL);
    auto start = host ? reinterpret_cast<ANativeActivity_createFunc *>(dlsym(host, "ANativeActivity_onCreate")) : nullptr;
    if (!start || start == ANativeActivity_onCreate || shared_dir.empty()) {
        __android_log_print(ANDROID_LOG_ERROR, "NX2ATurnip", "Missing host or trusted NX2A Turnip package");
        ANativeActivity_finish(a);
        return;
    }
    start(a, state, len);
}

extern "C" void *adrenotools_open_libvulkan(int mode, int flags, const char *tmp,
        const char *hooks, const char *dir, const char *name, const char *redirect, void **mapping) {
    if (shared_port) {
        if (!(flags & ADRENOTOOLS_DRIVER_CUSTOM) || !name || strcmp(name, driver) ||
            !hooks || shared_dir.empty()) return nullptr;
        // The isolated worker stages its override in this game's protected
        // library directory. The shared driver is never written by a benchmark.
        std::string local = std::string(hooks) + "/";
        bool trial = access((local + driver).c_str(), R_OK) == 0;
        dir = trial ? local.c_str() : shared_dir.c_str();
        __android_log_print(ANDROID_LOG_INFO, "NX2ATurnip", "Loading %s%s", dir, name);
        return nx2a_open_vulkan(mode, flags, tmp, hooks, dir, name, redirect, mapping);
    }
    return nx2a_open_vulkan(mode, flags, tmp, hooks, dir, name, redirect, mapping);
}
