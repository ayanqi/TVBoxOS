# 中文备注：修复首页资源站标题焦点被分类栏异步抢走；保留原左右切源补丁。
from pathlib import Path
import re
p = Path('app/src/main/java/com/github/tvbox/osc/ui/activity/HomeActivity.java')
s = p.read_text(encoding='utf-8')

def once(old, new, label):
    global s
    if s.count(old) != 1:
        raise SystemExit(label + ' 定位失败，已停止修改，避免破坏上游源码')
    s = s.replace(old, new, 1)

# 仅删除标题清缓存点击行为；确认键改为原有资源站列表。
a = '        tvName.setOnClickListener(new View.OnClickListener() {'
b = '        tvName.setOnLongClickListener(new View.OnLongClickListener() {'
if s.count(a) != 1 or s.count(b) != 1 or s.index(a) > s.index(b):
    raise SystemExit('标题点击事件定位失败')
i, j = s.index(a), s.index(b)
s = s[:i] + '''        // 修复：标题确认键只弹出切源列表，不再清理缓存并重启首页。
        tvName.setOnClickListener(v -> {
            if (dataInitOk && jarInitOk) showSiteSwitch();
            else jumpActivity(SettingActivity.class);
        });
''' + s[j:]

once('    private TextView tvName;', '''    private TextView tvName;
    // 修复：只在用户明确进入标题操作后保持焦点；按下键可正常返回分类。
    private boolean sourceTitleMode = false;
''', '标题字段')

# 阻止分类刷新时无条件抢焦点。
pattern = r'if \(firstChild != null(?: && \(tvName == null \|\| !tvName\.hasFocus\(\)\))?\) \{\s*mGridView\.setSelectedPosition\(0\);\s*firstChild\.requestFocus\(\);'
replacement = '''if (firstChild != null && !sourceTitleMode && getCurrentFocus() == null) {
                        mGridView.setSelectedPosition(0);
                        firstChild.requestFocus();'''
s, n = re.subn(pattern, replacement, s, count=1)
if n != 1: raise SystemExit('分类焦点回调定位失败')

once('        tvName.setOnKeyListener(new View.OnKeyListener() {', '''        // 修复：异步刷新导致标题失焦时，下一帧恢复焦点；不再触发点击事件。
        tvName.setOnFocusChangeListener((view, hasFocus) -> {
            if (hasFocus) {
                sourceTitleMode = true;
            } else if (sourceTitleMode) {
                tvName.post(() -> {
                    if (sourceTitleMode && !isActivityUnavailable() && tvName.isShown()
                            && !tvName.hasFocus()) tvName.requestFocus();
                });
            }
        });
        tvName.setOnKeyListener(new View.OnKeyListener() {''', '标题左右键监听')

once('                if (keyCode != KeyEvent.KEYCODE_DPAD_LEFT && keyCode != KeyEvent.KEYCODE_DPAD_RIGHT) return false;', '''                // 修复：只有明确按下下方向键才退出标题操作，避免被自动焦点跳转打断。
                if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
                    sourceTitleMode = false;
                    return false;
                }
                if (keyCode != KeyEvent.KEYCODE_DPAD_LEFT && keyCode != KeyEvent.KEYCODE_DPAD_RIGHT) return false;''', '方向键逻辑')

# 标题模式在分类加载后恢复；只有用户主动进入标题时才生效。
once('                tvName.clearAnimation();\n                homeSortLoading = false;', '''                tvName.clearAnimation();
                if (sourceTitleMode) tvName.post(() -> {
                    if (sourceTitleMode && !isActivityUnavailable() && tvName.isShown()) tvName.requestFocus();
                });
                homeSortLoading = false;''', '分类加载完成逻辑')

if 'switchHomeSourceByDirection(' not in s:
    raise SystemExit('未检测到原左右切源补丁')
p.write_text(s, encoding='utf-8')
print('焦点修复已应用：阻止分类抢焦点，失焦后恢复，向下键正常退出。')
