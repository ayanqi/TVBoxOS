# 中文备注：最小焦点补丁。只阻止分类列表刷新时抢走资源站标题焦点；不改清缓存、切源或播放器逻辑。
from pathlib import Path
import re
p = Path('app/src/main/java/com/github/tvbox/osc/ui/activity/HomeActivity.java')
s = p.read_text(encoding='utf-8')

def replace_one(old, new, label):
    global s
    if s.count(old) != 1:
        raise SystemExit('补丁中止：' + label + ' 不唯一或已变化')
    s = s.replace(old, new, 1)

# 只在用户主动进入标题后置位；下键退出时清除，不循环抢回焦点。
replace_one('    private TextView tvName;', '''    private TextView tvName;
    // 中文备注：用户正在标题上左右切源时，禁止分类列表自动抢焦点。
    private boolean sourceTitleActive = false;''', '标题字段')
replace_one('        tvName.setOnKeyListener(new View.OnKeyListener() {', '''        // 中文备注：标题获得焦点后记录状态，不主动触发点击或刷新。
        tvName.setOnFocusChangeListener((v, focused) -> {
            if (focused) sourceTitleActive = true;
        });
        tvName.setOnKeyListener(new View.OnKeyListener() {''', '标题按键监听')
replace_one('                if (keyCode != KeyEvent.KEYCODE_DPAD_LEFT && keyCode != KeyEvent.KEYCODE_DPAD_RIGHT) return false;', '''                // 中文备注：按下键主动返回分类，解除保护。
                if (keyCode == KeyEvent.KEYCODE_DPAD_DOWN && event.getAction() == KeyEvent.ACTION_DOWN) {
                    sourceTitleActive = false;
                    return false;
                }
                if (keyCode != KeyEvent.KEYCODE_DPAD_LEFT && keyCode != KeyEvent.KEYCODE_DPAD_RIGHT) return false;''', '方向键条件')
# 原来的分类数据刷新回调无条件 requestFocus，是本次唯一要限制的抢焦点点位。
pattern = r'if \(firstChild != null(?: && \(tvName == null \|\| !tvName\.hasFocus\(\)\))?\) \{(\s*mGridView\.setSelectedPosition\(0\);\s*firstChild\.requestFocus\(\);)'
s, n = re.subn(pattern, r'if (firstChild != null && !sourceTitleActive) {\1', s, count=1)
if n != 1:
    raise SystemExit('补丁中止：分类自动焦点代码未匹配')
if 'switchHomeSourceByDirection(' not in s:
    raise SystemExit('补丁中止：原左右切源补丁尚未应用')
p.write_text(s, encoding='utf-8')
print('最小焦点修复已应用；未加入焦点恢复循环。')
