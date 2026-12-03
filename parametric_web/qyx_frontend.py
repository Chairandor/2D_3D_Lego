"""Mount the architecture tool in the workflow navigation of the selected qyx UI."""
import re
from pathlib import Path

ASSETS = Path(__file__).with_name("frontend")
# The upstream home page builds this button group in Python before serving it.
MODE_SWITCH = re.compile(r'(<div class="mode-switch">)([^<]*(?:<button\b[^>]*>[^<]*</button>\s*)+)(</div>)')
MODE_BUTTON = '<button type="button" id="arch-tab-building" aria-controls="arch-workspace">参数化建筑</button>'
LEGACY_NAV = ('<nav class="arch-nav" aria-label="建模方式">'
              '<a href="#pipeline" id="arch-tab-original">原有工作台</a>'
              '<a href="#architecture" id="arch-tab-building">参数化建筑</a></nav>')


def augment_html(html: str) -> str:
    if 'id="arch-workspace"' in html:
        return html
    shell = '<div class="shell">'
    if not all(anchor in html for anchor in (shell, '</head>', '</body>')):
        raise ValueError('qyx 首页缺少工作台容器，请核对 demo 版本。')
    style = (ASSETS / 'architecture.css').read_text(encoding='utf-8')
    panel = (ASSETS / 'architecture.html').read_text(encoding='utf-8')
    script = (ASSETS / 'architecture.js').read_text(encoding='utf-8')
    if '<div class="mode-switch">' in html:
        def add_mode(match):
            opening, buttons, closing = match.groups()
            return opening + buttons + MODE_BUTTON + closing + panel

        html, changes = MODE_SWITCH.subn(add_mode, html, count=1)
        if not changes:
            raise ValueError('qyx 的模式选择栏结构已更改，请更新建筑入口适配。')
    else:
        html = html.replace(shell, shell + LEGACY_NAV + panel, 1)
    return (html.replace('</head>', f'<style>{style}</style></head>', 1)
            .replace('</body>', f'<script>{script}</script></body>', 1))
