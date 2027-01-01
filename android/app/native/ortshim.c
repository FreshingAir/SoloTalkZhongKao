// SoloTalk Android: ONNX Runtime C API 封装（ctypes 直接调用，不依赖 QJniObject）。
// 编译：NDK clang -shared -fPIC -I onnxruntime 头文件目录 -L <lib dir> -lonnxruntime
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <android/log.h>
#include "onnxruntime_c_api.h"

#define TAG "SoloORT"
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, TAG, __VA_ARGS__)
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, TAG, __VA_ARGS__)

static const OrtApi* g_api = NULL;
static OrtEnv* g_env = NULL;
static OrtSession* g_sess = NULL;
static OrtMemoryInfo* g_meminfo = NULL;
static char g_model[1024] = "";
static char g_err[1024] = "";
static int g_hid = 0;
static int g_nin = 0;
static char g_in_names[8][128];
static char g_out_name[128];
static char g_ver[96] = "";

static void set_err_status(const char* where, OrtStatus* st) {
    if (st) {
        const char* msg = g_api ? g_api->GetErrorMessage(st) : "no api";
        snprintf(g_err, sizeof(g_err), "%s: %s", where, msg ? msg : "?");
        LOGE("%s: %s", where, msg ? msg : "?");
        if (g_api) g_api->ReleaseStatus(st);
    }
}

static int ensure_api(void) {
    if (g_api) return 0;
    const OrtApiBase* base = OrtGetApiBase();
    if (!base) {
        snprintf(g_err, sizeof(g_err), "OrtGetApiBase returned NULL");
        return -1;
    }
    const char* vs = base->GetVersionString ? base->GetVersionString() : "?";
    snprintf(g_ver, sizeof(g_ver), "%s", vs ? vs : "?");
    const OrtApi* api = NULL;
    uint32_t used = 0;
    for (uint32_t v = (uint32_t)ORT_API_VERSION; v >= 8; --v) {
        api = base->GetApi(v);
        if (api) { used = v; break; }
    }
    if (!api) {
        snprintf(g_err, sizeof(g_err), "GetApi failed (header version %d, runtime %s)", ORT_API_VERSION, g_ver);
        return -1;
    }
    g_api = api;
    LOGI("ORT runtime %s api version %u", g_ver, used);
    return 0;
}

static void release_session(void) {
    if (g_sess) { g_api->ReleaseSession(g_sess); g_sess = NULL; }
    g_model[0] = 0;
    g_hid = 0;
    g_nin = 0;
}

const char* st_ort_version(void) {
    ensure_api();
    return g_ver;
}

const char* st_ort_last_error(void) {
    return g_err;
}

int st_ort_init(const char* model_path) {
    g_err[0] = 0;
    if (ensure_api() != 0) return -1;
    if (g_sess && strcmp(g_model, model_path) == 0) return 0;
    release_session();
    if (g_env == NULL) {
        OrtStatus* st = g_api->CreateEnv(ORT_LOGGING_LEVEL_ERROR, "solotalk", &g_env);
        if (st) { set_err_status("CreateEnv", st); return -1; }
    }
    if (g_meminfo == NULL) {
        OrtStatus* st = g_api->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &g_meminfo);
        if (st) { set_err_status("CreateCpuMemoryInfo", st); return -1; }
    }
    OrtSessionOptions* so = NULL;
    OrtStatus* st = g_api->CreateSessionOptions(&so);
    if (st) { set_err_status("CreateSessionOptions", st); return -1; }
    g_api->SetIntraOpNumThreads(so, 2);
    g_api->SetInterOpNumThreads(so, 1);
    st = g_api->SetSessionGraphOptimizationLevel(so, ORT_ENABLE_ALL);
    if (st) { set_err_status("SetSessionGraphOptimizationLevel", st); g_api->ReleaseSessionOptions(so); return -1; }
    st = g_api->CreateSession(g_env, model_path, so, &g_sess);
    g_api->ReleaseSessionOptions(so);
    if (st) { set_err_status("CreateSession", st); g_sess = NULL; return -1; }

    OrtAllocator* alloc = NULL;
    st = g_api->GetAllocatorWithDefaultOptions(&alloc);
    if (st) { set_err_status("GetAllocatorWithDefaultOptions", st); return -1; }
    size_t nin = 0;
    st = g_api->SessionGetInputCount(g_sess, &nin);
    if (st) { set_err_status("SessionGetInputCount", st); release_session(); return -1; }
    if (nin == 0 || nin > 8) {
        snprintf(g_err, sizeof(g_err), "unexpected input count %d", (int)nin);
        release_session();
        return -1;
    }
    g_nin = (int)nin;
    for (int i = 0; i < g_nin; ++i) {
        char* nm = NULL;
        st = g_api->SessionGetInputName(g_sess, (size_t)i, alloc, &nm);
        if (st) { set_err_status("SessionGetInputName", st); release_session(); return -1; }
        snprintf(g_in_names[i], sizeof(g_in_names[i]), "%s", nm ? nm : "");
        g_api->AllocatorFree(alloc, nm);
        if (strcmp(g_in_names[i], "input_ids") != 0 &&
            strcmp(g_in_names[i], "attention_mask") != 0 &&
            strcmp(g_in_names[i], "token_type_ids") != 0) {
            snprintf(g_err, sizeof(g_err), "unsupported model input: %s", g_in_names[i]);
            release_session();
            return -1;
        }
    }
    size_t nout = 0;
    st = g_api->SessionGetOutputCount(g_sess, &nout);
    if (st || nout < 1) { if (st) set_err_status("SessionGetOutputCount", st); release_session(); return -1; }
    char* on = NULL;
    st = g_api->SessionGetOutputName(g_sess, 0, alloc, &on);
    if (st) { set_err_status("SessionGetOutputName", st); release_session(); return -1; }
    snprintf(g_out_name, sizeof(g_out_name), "%s", on ? on : "");
    g_api->AllocatorFree(alloc, on);
    snprintf(g_model, sizeof(g_model), "%s", model_path);
    LOGI("session ready: inputs=%d (%s,%s,%s) output=%s", g_nin,
         g_in_names[0], g_nin > 1 ? g_in_names[1] : "-", g_nin > 2 ? g_in_names[2] : "-", g_out_name);
    return 0;
}

// ids: n_tokens 个 int64 token id；out: 至少 cap 个 float；返回 hidden 维度（>0）或负值错误。
int st_ort_embed(const int64_t* ids, int n_tokens, float* out, int cap) {
    g_err[0] = 0;
    if (!g_api || !g_sess) { snprintf(g_err, sizeof(g_err), "session not initialized"); return -1; }
    if (n_tokens <= 0 || n_tokens > 512) { snprintf(g_err, sizeof(g_err), "bad token count %d", n_tokens); return -1; }
    size_t bytes = (size_t)n_tokens * sizeof(int64_t);
    int64_t* ids_buf = (int64_t*)malloc(bytes);
    int64_t* mask_buf = (int64_t*)malloc(bytes);
    int64_t* type_buf = (int64_t*)calloc((size_t)n_tokens, sizeof(int64_t));
    if (!ids_buf || !mask_buf || !type_buf) {
        free(ids_buf); free(mask_buf); free(type_buf);
        snprintf(g_err, sizeof(g_err), "out of memory");
        return -1;
    }
    memcpy(ids_buf, ids, bytes);
    for (int i = 0; i < n_tokens; ++i) mask_buf[i] = 1;
    int64_t shape[2] = {1, (int64_t)n_tokens};

    int rc = -1;
    OrtValue* vals[8] = {0};
    int nvals = 0;
    OrtValue* outv = NULL;
    OrtTensorTypeAndShapeInfo* info = NULL;
    for (int i = 0; i < g_nin; ++i) {
        const char* nm = g_in_names[i];
        void* data;
        if (strcmp(nm, "input_ids") == 0) data = ids_buf;
        else if (strcmp(nm, "attention_mask") == 0) data = mask_buf;
        else data = type_buf;
        OrtStatus* st = g_api->CreateTensorWithDataAsOrtValue(
            g_meminfo, data, bytes, shape, 2, ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64, &vals[i]);
        if (st) { set_err_status("CreateTensorWithDataAsOrtValue", st); goto cleanup; }
        nvals = i + 1;
    }
    const char* out_names[1];
    out_names[0] = g_out_name;
    const char* in_names[8];
    for (int i = 0; i < g_nin; ++i) in_names[i] = g_in_names[i];
    {
        OrtStatus* st = g_api->Run(g_sess, NULL, in_names,
                                   (const OrtValue* const*)vals, (size_t)g_nin,
                                   out_names, 1, &outv);
        if (st) { set_err_status("Run", st); goto cleanup; }
    }
    {
        OrtStatus* st = g_api->GetTensorTypeAndShape(outv, &info);
        if (st) { set_err_status("GetTensorTypeAndShape", st); goto cleanup; }
        size_t nd = 0;
        st = g_api->GetDimensionsCount(info, &nd);
        if (st) { set_err_status("GetDimensionsCount", st); goto cleanup; }
        if (nd != 3) { snprintf(g_err, sizeof(g_err), "unexpected output rank %d", (int)nd); goto cleanup; }
        int64_t dims[3] = {0, 0, 0};
        st = g_api->GetDimensions(info, dims, 3);
        if (st) { set_err_status("GetDimensions", st); goto cleanup; }
        int hid = (int)dims[2];
        if (hid <= 0 || cap < hid || dims[0] != 1 || dims[1] != (int64_t)n_tokens) {
            snprintf(g_err, sizeof(g_err), "unexpected output shape [%d,%d,%d] cap=%d", (int)dims[0], (int)dims[1], hid, cap);
            goto cleanup;
        }
        void* raw = NULL;
        st = g_api->GetTensorMutableData(outv, &raw);
        if (st) { set_err_status("GetTensorMutableData", st); goto cleanup; }
        memcpy(out, raw, (size_t)hid * sizeof(float));   // CLS pooling: 取第 0 个 token
        g_hid = hid;
        rc = hid;
    }
cleanup:
    if (info) g_api->ReleaseTensorTypeAndShapeInfo(info);
    if (outv) g_api->ReleaseValue(outv);
    for (int i = 0; i < nvals; ++i) if (vals[i]) g_api->ReleaseValue(vals[i]);
    free(ids_buf); free(mask_buf); free(type_buf);
    return rc;
}
