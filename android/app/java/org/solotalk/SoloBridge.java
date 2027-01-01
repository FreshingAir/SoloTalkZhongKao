package org.solotalk;

import android.app.Activity;
import android.content.pm.PackageManager;

import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.LongBuffer;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OnnxValue;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtSession;

/** SoloTalk Android 桥接：权限 / 路径 / onnxruntime Java API 推理 */
public class SoloBridge {
    private static OrtEnvironment env;
    private static final Map<String, OrtSession> sessions = new HashMap<>();

    private static Activity act() throws Exception {
        Class<?> c = Class.forName("org.kivy.android.PythonActivity");
        return (Activity) c.getField("mActivity").get(null);
    }

    public static String hasRecordPermission() {
        try {
            return act().checkSelfPermission("android.permission.RECORD_AUDIO")
                    == PackageManager.PERMISSION_GRANTED ? "1" : "0";
        } catch (Throwable t) {
            return "err:" + t;
        }
    }

    public static void requestRecordPermission() {
        try {
            act().requestPermissions(new String[]{"android.permission.RECORD_AUDIO"}, 1001);
        } catch (Throwable t) {
        }
    }

    public static String nativeLibraryDir() {
        try {
            return act().getApplicationInfo().nativeLibraryDir;
        } catch (Throwable t) {
            return "";
        }
    }

    public static String apkPath() {
        try {
            return act().getApplicationInfo().sourceDir;
        } catch (Throwable t) {
            return "";
        }
    }

    public static String deviceInfo() {
        try {
            return android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL
                    + " Android " + android.os.Build.VERSION.RELEASE;
        } catch (Throwable t) {
            return "?";
        }
    }

    /** 计算一句文本的 embedding：idsCsv 为 "[CLS] id ... [SEP]" 逗号分隔；结果 float32[hidden] 小端写入 outPath */
    public static String embed(String modelPath, String idsCsv, String outPath) {
        try {
            if (env == null) env = OrtEnvironment.getEnvironment();
            OrtSession s = sessions.get(modelPath);
            if (s == null) {
                OrtSession.SessionOptions so = new OrtSession.SessionOptions();
                try {
                    so.setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT);
                } catch (Throwable ignore) {}
                try {
                    so.setIntraOpNumThreads(2);
                } catch (Throwable ignore) {}
                s = env.createSession(modelPath, so);
                sessions.put(modelPath, s);
            }
            String[] ia = idsCsv.split(",");
            int n = ia.length;
            long[] ids = new long[n];
            long[] msk = new long[n];
            long[] tt = new long[n];
            for (int i = 0; i < n; i++) {
                ids[i] = Long.parseLong(ia[i].trim());
                msk[i] = 1L;
                tt[i] = 0L;
            }
            long[] shape = new long[]{1, n};
            Set<String> inNames = s.getInputNames();
            Map<String, OnnxTensor> feeds = new HashMap<>();
            try {
                if (!inNames.contains("input_ids")) return "ERR:no input_ids, inputs=" + inNames;
                feeds.put("input_ids", OnnxTensor.createTensor(env, LongBuffer.wrap(ids), shape));
                if (inNames.contains("attention_mask"))
                    feeds.put("attention_mask", OnnxTensor.createTensor(env, LongBuffer.wrap(msk), shape));
                if (inNames.contains("token_type_ids"))
                    feeds.put("token_type_ids", OnnxTensor.createTensor(env, LongBuffer.wrap(tt), shape));
                OrtSession.Result r = s.run(feeds);
                try {
                    OnnxValue v = r.get(0);
                    Object o = v.getValue();
                    if (!(o instanceof float[][][])) return "ERR:unexpected output type " + (o == null ? "null" : o.getClass().getName());
                    float[][][] out = (float[][][]) o;
                    float[] cls = out[0][0];
                    ByteBuffer bb = ByteBuffer.allocate(cls.length * 4).order(ByteOrder.LITTLE_ENDIAN);
                    for (float f : cls) bb.putFloat(f);
                    FileOutputStream fos = new FileOutputStream(outPath);
                    try {
                        fos.write(bb.array());
                    } finally {
                        fos.close();
                    }
                    return "OK:" + cls.length + ":" + out[0].length;
                } finally {
                    r.close();
                }
            } finally {
                for (OnnxTensor t : feeds.values()) {
                    try { t.close(); } catch (Throwable ignore) {}
                }
            }
        } catch (Throwable t) {
            StringWriter sw = new StringWriter();
            t.printStackTrace(new PrintWriter(sw));
            String s = sw.toString();
            return "ERR:" + (s.length() > 1200 ? s.substring(0, 1200) : s);
        }
    }
}
