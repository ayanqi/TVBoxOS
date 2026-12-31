# -*- coding: utf-8 -*-
"""
07_poster_focus_zoom.py
中文备注：海报“选中放大”效果（遥控器焦点移到海报上时放大，离开时恢复）。
  1. 生成 util/PosterFocusZoom.java：
     - 焦点进入放大到 SCALE 倍，离开恢复 1 倍（在原有焦点动画之后执行，避免被覆盖）；
     - 保留原有的焦点监听（链式调用，不替换）；
     - 关闭列表及其上一层的裁切（clipChildren / clipToPadding），放大后不被截掉；
     - 让选中的海报最后绘制（显示在最上层），不被相邻海报挡住。
  2. 在快速搜索、首页热播、分类网格、收藏 4 个适配器的 convert() 开头挂上放大效果。
  3. ImgUtil 加载海报时按 LOAD_SCALE 倍分辨率加载，放大后依然清晰。
  参数（放大倍数、动画时长、加载倍率）在下方 CONFIG 中修改。
注意：依赖 fork 中的 ImgUtil 与这 4 个适配器，需在编译 fork 的 workflow 中、06 补丁之后执行。
用法：在源码根目录执行  python3 patches/07_poster_focus_zoom.py "$PWD"
"""
import os
import re
import sys

# ===================== 中文备注：可调参数 =====================
SCALE = "1.30f"        # 选中放大倍数（预览里选的值），建议 1.2f ~ 1.4f
DURATION_MS = 200      # 放大/恢复动画时长（毫秒）
LOAD_SCALE = "1.5f"    # 海报加载分辨率倍率；放大倍数越大可适当调高，机器内存小可改回 1.0f
# ===========================================================

PATCH_NAME = "07_poster_focus_zoom"
BASE = "app/src/main/java/com/github/tvbox/osc/"
CLS_REL = BASE + "util/PosterFocusZoom.java"
IMG_REL = BASE + "util/ImgUtil.java"
ADAPTERS = [
    BASE + "ui/adapter/FastSearchAdapter.java",   # 快速搜索
    BASE + "ui/adapter/HomeHotVodAdapter.java",   # 首页推荐/热播
    BASE + "ui/adapter/GridAdapter.java",         # 分类网格/列表
    BASE + "ui/adapter/CollectAdapter.java",      # 收藏
]
FQN = "com.github.tvbox.osc.util.PosterFocusZoom"
ATTACH_LINE = FQN + ".attach(helper.itemView); // 中文备注：海报选中放大"
IMG_OLD = "options = options.override(newWidth, newHeight);"
IMG_NEW = ("options = options.override(" + FQN + ".loadSize(newWidth), " + FQN + ".loadSize(newHeight)); "
           "// 中文备注：按更高分辨率加载，选中放大后依然清晰")


def fail(msg):
    print("[补丁失败] %s：%s" % (PATCH_NAME, msg))
    sys.exit(1)


def find_root():
    """中文备注：查找源码根目录，顺序：命令行参数 / 当前目录 / GITHUB_WORKSPACE / 脚本上一级。"""
    starts = []
    if len(sys.argv) > 1:
        starts.append(sys.argv[1])
    starts.append(os.getcwd())
    if os.environ.get("GITHUB_WORKSPACE"):
        starts.append(os.environ["GITHUB_WORKSPACE"])
    starts.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    for start in starts:
        d = os.path.abspath(start)
        while True:
            if os.path.isfile(os.path.join(d, IMG_REL)):
                return d
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    fail("找不到 %s（需在编译 fork 的 workflow 中执行）" % IMG_REL)


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline, bom


def write_text(path, text, newline, bom):
    data = text.replace("\n", newline).encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    with open(path, "wb") as f:
        f.write(data)


CLASS_SRC = """package com.github.tvbox.osc.util;

import android.view.View;
import android.view.ViewGroup;
import android.view.ViewParent;

import androidx.recyclerview.widget.RecyclerView;

import java.util.WeakHashMap;

/**
 * 中文备注：海报选中放大。由 patches/07_poster_focus_zoom.py 生成，请勿手改（参数在补丁开头修改）。
 */
public class PosterFocusZoom {
    public static final float SCALE = %(scale)s;          // 选中放大倍数
    public static final long DURATION = %(duration)dL;    // 动画时长（毫秒）
    public static final float LOAD_SCALE = %(load)s;      // 海报加载分辨率倍率

    private static final WeakHashMap<View, Boolean> ATTACHED = new WeakHashMap<>();
    private static final WeakHashMap<View, Boolean> PREPARED = new WeakHashMap<>();

    // 中文备注：加载尺寸按倍率放大（0 或负数保持不变）
    public static int loadSize(int size) {
        return size > 0 ? Math.round(size * LOAD_SCALE) : size;
    }

    // 中文备注：给海报条目挂上焦点放大；同一个 View 只挂一次，且保留原有的焦点监听
    public static void attach(final View item) {
        if (item == null || ATTACHED.containsKey(item)) return;
        ATTACHED.put(item, Boolean.TRUE);
        final View.OnFocusChangeListener old = item.getOnFocusChangeListener();
        item.setOnFocusChangeListener(new View.OnFocusChangeListener() {
            @Override
            public void onFocusChange(final View v, boolean hasFocus) {
                if (old != null) old.onFocusChange(v, hasFocus);
                prepareParent(v);
                // 中文备注：延后一帧执行，确保在原有焦点动画（如 1.05 倍）之后生效
                v.post(new Runnable() {
                    @Override
                    public void run() {
                        float s = v.hasFocus() ? SCALE : 1f;
                        v.animate().scaleX(s).scaleY(s).setDuration(DURATION).start();
                        ViewParent p = v.getParent();
                        if (p instanceof View) ((View) p).invalidate();
                    }
                });
            }
        });
        // 中文备注：条目被复用时如果已带焦点，立即放大
        if (item.hasFocus()) {
            item.setScaleX(SCALE);
            item.setScaleY(SCALE);
        }
    }

    // 中文备注：关闭裁切，并让选中的条目最后绘制（显示在最上层）
    private static void prepareParent(View item) {
        ViewParent p = item.getParent();
        if (!(p instanceof ViewGroup) || PREPARED.containsKey((View) p)) return;
        PREPARED.put((View) p, Boolean.TRUE);
        ViewGroup parent = (ViewGroup) p;
        parent.setClipChildren(false);
        parent.setClipToPadding(false);
        ViewParent gp = parent.getParent();
        if (gp instanceof ViewGroup) {
            ((ViewGroup) gp).setClipChildren(false);
            ((ViewGroup) gp).setClipToPadding(false);
        }
        if (parent instanceof RecyclerView) {
            final RecyclerView rv = (RecyclerView) parent;
            try {
                rv.setChildDrawingOrderCallback(new RecyclerView.ChildDrawingOrderCallback() {
                    @Override
                    public int onGetChildDrawingOrder(int childCount, int i) {
                        View focused = rv.getFocusedChild();
                        int idx = focused == null ? -1 : rv.indexOfChild(focused);
                        if (idx < 0 || idx >= childCount) return i;
                        if (i == childCount - 1) return idx;  // 选中项最后绘制
                        return i >= idx ? i + 1 : i;
                    }
                });
            } catch (Throwable ignored) {
                // 中文备注：个别自定义列表不支持时忽略，只是不置顶，不影响放大
            }
        }
    }
}
"""

CONVERT_RE = re.compile(r"protected\s+void\s+convert\s*\(\s*BaseViewHolder\s+helper\s*,[^)]*\)\s*\{[^\n]*\n")


def patch_adapter(root, rel):
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        fail("找不到适配器 " + rel)
    text, nl, bom = read_text(path)
    if ATTACH_LINE in text:
        print("  %s：已挂载，跳过" % os.path.basename(rel))
        return
    ms = list(CONVERT_RE.finditer(text))
    if len(ms) != 1:
        fail("%s 中 convert(BaseViewHolder helper, ...) 方法找到 %d 个（应为 1 个）" % (rel, len(ms)))
    m = ms[0]
    nxt = text[m.end():].split("\n", 1)[0]
    indent = re.match(r"[ \t]*", nxt).group(0) or "        "
    text = text[:m.end()] + indent + ATTACH_LINE + "\n" + text[m.end():]
    write_text(path, text, nl, bom)
    print("  %s：已挂载选中放大" % os.path.basename(rel))


def patch_imgutil(root):
    path = os.path.join(root, IMG_REL)
    text, nl, bom = read_text(path)
    if IMG_NEW in text:
        print("  ImgUtil：加载分辨率已修改，跳过")
        return
    c = text.count(IMG_OLD)
    if c != 2:
        fail("ImgUtil 中 “%s” 出现 %d 次（应为 2 次，两个 load 方法各一次）" % (IMG_OLD, c))
    text = text.replace(IMG_OLD, IMG_NEW)
    write_text(path, text, nl, bom)
    print("  ImgUtil：海报按 %s 倍分辨率加载" % LOAD_SCALE)


def main():
    print("[%s] 开始（放大 %s 倍，加载 %s 倍）" % (PATCH_NAME, SCALE, LOAD_SCALE))
    root = find_root()
    with open(os.path.join(root, CLS_REL), "w", encoding="utf-8", newline="\n") as f:
        f.write(CLASS_SRC % {"scale": SCALE, "duration": DURATION_MS, "load": LOAD_SCALE})
    print("  已生成 " + CLS_REL)
    for rel in ADAPTERS:
        patch_adapter(root, rel)
    patch_imgutil(root)
    print("[%s] 完成" % PATCH_NAME)


if __name__ == "__main__":
    main()
