"""Mount the architecture tool in the workflow navigation of the selected qyx UI."""
from pathlib import Path

ASSETS = Path(__file__).with_name("frontend")
MODE_BUTTON = '<button type="button" id="arch-tab-building" aria-controls="arch-workspace">参数化建筑</button>'
PREVIEW_BUTTON = '<button id="modeArButton"'
IMAGE_WORKFLOW = '<div id="imageWorkflow"'


def augment_html(html: str) -> str:
    if 'id="arch-workspace"' in html:
        return html
    if not all(anchor in html for anchor in (PREVIEW_BUTTON, IMAGE_WORKFLOW, '</head>', '</body>')):
        raise ValueError('qyx 首页缺少工作台入口，请使用本版本的 scripts/launchers/pipeline_ui.py。')
    style = (ASSETS / 'architecture.css').read_text(encoding='utf-8')
    panel = (ASSETS / 'architecture.html').read_text(encoding='utf-8')
    script = (ASSETS / 'architecture.js').read_text(encoding='utf-8')
    return (html.replace(PREVIEW_BUTTON, MODE_BUTTON + PREVIEW_BUTTON, 1)
            .replace(IMAGE_WORKFLOW, panel + IMAGE_WORKFLOW, 1)
            .replace('</head>', f'<style>{style}</style></head>', 1)
            .replace('</body>', f'<script>{script}</script></body>', 1))
