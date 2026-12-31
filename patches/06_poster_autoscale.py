# -*- coding: utf-8 -*-
"""
06_poster_autoscale.py（v2，按 ImgUtil + Glide 实际代码重写）
中文备注：海报自动缩放、完整显示。
  原因：ImgUtil.load(url, view, 圆角, 宽, 高, label) 使用 Glide 的 CenterCrop，并把 ImageView 设为 CENTER_CROP，
        横版封面放进竖版格子（如 214x280）时两侧被裁掉。
  做法：
  1. 生成 util/PosterFitCrop.java（Glide BitmapTransformation）：
     - 图片比例与格子相差 <8%：与原来一样居中裁切（普通竖版海报不变）；
     - 相差较大：整张图等比缩小居中完整显示，空白处用同一张图放大压暗做背景。
     输出尺寸与格子一致，所以 ImageView 的 CENTER_CROP 不会再裁掉任何内容。
  2. 把 6 参数 load 方法里的 “new CenterCrop(), ...” 换成 “new PosterFitCrop(), ...”（搜索页、首页热播、无样式的分类网格）。
  3. 7 参数 load（带 ScaleType，首页分类网格在配置了 style 时使用 FIT_XY）：原来 FitCenter + FIT_XY 会把横图拉伸变形，
     改为：传入 FIT_CENTER / CENTER_INSIDE 时仍用 FitCenter，其他（FIT_XY、CENTER_CROP 等）改用 PosterFitCrop。
  圆角保持不变。
  注意：ImgUtil 是 fork（ayanqi/TVBoxOS）中的类，必须在编译 fork 的 workflow 中执行。
用法：在源码根目录执行  python3 patches/06_poster_autoscale.py "$PWD"
"""
import os
import sys

PATCH_NAME = "06_poster_autoscale"
IMG_REL = "app/src/main/java/com/github/tvbox/osc/util/ImgUtil.java"
CLS_REL = "app/src/main/java/com/github/tvbox/osc/util/PosterFitCrop.java"
OLD = ".transform(new CenterCrop(), new RoundedCorners(roundingRadius));"
NEW = ".transform(new PosterFitCrop(), new RoundedCorners(roundingRadius)); // 中文备注：海报自动缩放、完整显示（原为 CenterCrop）"
OLD2 = ".transform(new FitCenter(), new RoundedCorners(roundingRadius));"
NEW2 = (".transform((scaleType == ImageView.ScaleType.FIT_CENTER || scaleType == ImageView.ScaleType.CENTER_INSIDE) "
        "? new FitCenter() : new PosterFitCrop(), new RoundedCorners(roundingRadius)); "
        "// 中文备注：FIT_XY 等方式下改用 PosterFitCrop，避免横图被拉伸变形")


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
    fail("找不到 %s（ImgUtil 只在 fork 中存在，请在编译 fork 的 workflow 中执行本补丁）" % IMG_REL)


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

import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;

import androidx.annotation.NonNull;

import com.bumptech.glide.load.engine.bitmap_recycle.BitmapPool;
import com.bumptech.glide.load.resource.bitmap.BitmapTransformation;
import com.bumptech.glide.load.resource.bitmap.TransformationUtils;

import java.nio.charset.Charset;
import java.security.MessageDigest;

/**
 * 中文备注：海报自动缩放（完整显示）。由 patches/06_poster_autoscale.py 生成，请勿手改。
 * 图片比例与格子相差 <8%：居中裁切（与原 CenterCrop 一致）；
 * 相差较大：整张图等比缩小居中显示，四周用同一张图放大压暗做背景。输出尺寸始终等于格子尺寸。
 */
public class PosterFitCrop extends BitmapTransformation {
    private static final String ID = "com.github.tvbox.osc.util.PosterFitCrop.v1";
    private static final byte[] ID_BYTES = ID.getBytes(Charset.forName("UTF-8"));

    @Override
    protected Bitmap transform(@NonNull BitmapPool pool, @NonNull Bitmap toTransform, int outWidth, int outHeight) {
        int sw = toTransform.getWidth();
        int sh = toTransform.getHeight();
        if (sw <= 0 || sh <= 0 || outWidth <= 0 || outHeight <= 0) return toTransform;
        float srcRatio = sw / (float) sh;
        float dstRatio = outWidth / (float) outHeight;
        // 中文备注：比例接近，沿用原来的居中裁切
        if (Math.abs(srcRatio - dstRatio) / dstRatio < 0.08f) {
            return TransformationUtils.centerCrop(pool, toTransform, outWidth, outHeight);
        }
        Bitmap.Config config = toTransform.getConfig() != null ? toTransform.getConfig() : Bitmap.Config.ARGB_8888;
        Bitmap out = pool.get(outWidth, outHeight, config);
        Canvas canvas = new Canvas(out);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
        // 中文备注：背景——同一张图放大铺满后压暗
        float bg = Math.max(outWidth / (float) sw, outHeight / (float) sh);
        float bw = sw * bg, bh = sh * bg;
        canvas.drawBitmap(toTransform, null, new RectF((outWidth - bw) / 2f, (outHeight - bh) / 2f, (outWidth + bw) / 2f, (outHeight + bh) / 2f), paint);
        canvas.drawColor(0xB3000000);
        // 中文备注：前景——整张图等比缩放、居中、完整显示
        float fg = Math.min(outWidth / (float) sw, outHeight / (float) sh);
        float fw = sw * fg, fh = sh * fg;
        canvas.drawBitmap(toTransform, null, new RectF((outWidth - fw) / 2f, (outHeight - fh) / 2f, (outWidth + fw) / 2f, (outHeight + fh) / 2f), paint);
        canvas.setBitmap(null);
        return out;
    }

    @Override
    public boolean equals(Object o) {
        return o instanceof PosterFitCrop;
    }

    @Override
    public int hashCode() {
        return ID.hashCode();
    }

    @Override
    public void updateDiskCacheKey(@NonNull MessageDigest messageDigest) {
        messageDigest.update(ID_BYTES);
    }
}
"""


def main():
    print("[%s] 开始" % PATCH_NAME)
    root = find_root()
    path = os.path.join(root, IMG_REL)
    text, nl, bom = read_text(path)
    with open(os.path.join(root, CLS_REL), "w", encoding="utf-8", newline="\n") as f:
        f.write(CLASS_SRC)
    print("  已生成 " + CLS_REL)
    changed = False
    # 中文备注：第 1 处——6 参数 load（CENTER_CROP）
    if NEW in text:
        print("  6 参数 load 已修改过，跳过")
    else:
        c = text.count(OLD)
        if c != 1:
            fail("ImgUtil 中 “%s” 出现 %d 次（应为 1 次），源码可能已变化" % (OLD, c))
        idx = text.index(OLD)
        head = text.rfind("public static void load(", 0, idx)
        if head < 0 or "String label) {" not in text[head:idx] or "CENTER_CROP" not in text[head:idx]:
            fail("CenterCrop 不在预期的 load(url, view, 圆角, 宽, 高, label) 方法中")
        text = text.replace(OLD, NEW)
        changed = True
        print("  6 参数 load：CenterCrop -> PosterFitCrop")
    # 中文备注：第 2 处——7 参数 load（带 ScaleType）
    if NEW2 in text:
        print("  7 参数 load 已修改过，跳过")
    else:
        c = text.count(OLD2)
        if c != 1:
            fail("ImgUtil 中 “%s” 出现 %d 次（应为 1 次），源码可能已变化" % (OLD2, c))
        idx = text.index(OLD2)
        head = text.rfind("public static void load(", 0, idx)
        if head < 0 or "ImageView.ScaleType scaleType) {" not in text[head:idx]:
            fail("FitCenter 不在预期的 load(..., ImageView.ScaleType scaleType) 方法中")
        text = text.replace(OLD2, NEW2)
        changed = True
        print("  7 参数 load：FIT_XY 等方式改用 PosterFitCrop")
    if changed:
        write_text(path, text, nl, bom)
    print("[%s] 完成" % PATCH_NAME)


if __name__ == "__main__":
    main()
