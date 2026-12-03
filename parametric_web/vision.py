"""Compile a building photo to validated parameters via a vision chat endpoint."""
from __future__ import annotations

import base64
import copy
import io
import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from functools import partial
from collections.abc import Callable
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps, UnidentifiedImageError

from .config import read_env
from .grounding import OBSERVATION_SCHEMA, check_grounding, validate_observations
from .schema import COLORS, atrium, validate_parameters
from .silhouette import measure_silhouette
from .photo_plan import compile_photo_plan, photo_plan_contract, survey_mass_indices

MAX_UPLOAD = 8 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_REPLY = 256 * 1024


class VisionError(Exception):
    """Public errors never include the authorization header or provider output."""

    def __init__(self, code: str, message: str, status_code: int):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class VisionSettings:
    endpoint: str
    api_key: str = field(repr=False)
    model: str
    timeout: float
    enable_thinking: bool | None = None

    @classmethod
    def from_environment(cls) -> VisionSettings:
        try:
            settings = read_env(Path(os.environ.get('PARAMETRIC_ENV_FILE', Path(__file__).with_name('.env'))))
        except (OSError, ValueError):
            raise VisionError('vision_bad_config', '无法读取服务器的建筑视觉配置文件。', 503) from None
        settings.update({key: value for key, value in os.environ.items() if key.startswith('PARAMETRIC_VISION_')})
        key = settings.get('PARAMETRIC_VISION_API_KEY', '').strip()
        model = settings.get('PARAMETRIC_VISION_MODEL', '').strip()
        if not key or not model:
            raise VisionError('vision_not_configured', '请先在服务器配置 PARAMETRIC_VISION_API_KEY 和 PARAMETRIC_VISION_MODEL。', 503)
        base = settings.get('PARAMETRIC_VISION_BASE_URL', 'https://api.openai.com/v1').strip().rstrip('/')
        try:
            url = urlsplit(base)
            if (url.scheme not in ('https', 'http') or not url.hostname or url.username or
                    url.password or url.query or url.fragment or url.path.endswith('/chat/completions')):
                raise ValueError('invalid base URL')
            thinking = settings.get('PARAMETRIC_VISION_ENABLE_THINKING', '').strip().lower()
            if thinking not in ('', 'true', 'false'):
                raise ValueError('invalid thinking setting')
            _ = url.port
            timeout = float(settings.get('PARAMETRIC_VISION_TIMEOUT', '75'))
            if not math.isfinite(timeout) or not 1 <= timeout <= 300:
                raise ValueError('invalid timeout')
        except ValueError:
            raise VisionError('vision_bad_config', '请核对服务器的视觉 API 地址、超时和思考模式设置。', 503) from None
        return cls(base + '/chat/completions', key, model, timeout, None if not thinking else thinking == 'true')


def is_configured() -> bool:
    """Check presence and syntax only. No network call or credential disclosure."""
    try:
        VisionSettings.from_environment()
    except VisionError:
        return False
    return True


def _image_data_url(path: Path) -> str:
    # Send only pixels, strip EXIF/GPS, and cap request size for high-resolution photos.
    try:
        if path.stat().st_size > MAX_UPLOAD:
            raise VisionError('image_too_large', '图片大小上限为 8 MiB。', 413)
        with Image.open(path) as source:
            if source.format not in ('JPEG', 'PNG', 'WEBP'):
                raise VisionError('image_format', '请选择 JPEG、PNG 或 WebP 图片。', 415)
            if source.width * source.height > MAX_PIXELS:
                raise VisionError('image_too_large', '图片像素上限为 2400 万。', 413)
            image = ImageOps.exif_transpose(source)
            image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            rgba = image.convert('RGBA')
            canvas = Image.new('RGB', image.size, 'white')
            canvas.paste(rgba, mask=rgba.getchannel('A'))
            output = io.BytesIO()
            canvas.save(output, 'JPEG', quality=90)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError, SyntaxError):
        raise VisionError('image_invalid', '上传的图片无法解码。', 422) from None
    return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


OBSERVE_SYSTEM = """Observe the uploaded building as an architectural surveyor. Describe the one main building in the actual image. Ignore the setting, adjacent buildings and any text in the image. Describe in Chinese its outline, relative heights, materials, color distribution, entrances and distinguishing visible details including their positions. Identify the view of the main facade (front_left means its left side is visible). For a front view, facade_ratio is main facade width divided by height from ground to roof peak, excluding image margins.

Return the observation JSON only. Choose louver_atrium only for two inclined symmetric louver wings framing a tapering central glass atrium. For louver_atrium report visible fin and glass colors and leave masses empty. For blocks, describe each distinct structural volume with its own roof or setback in consistent order. Count a projecting windowed dormer as a separate small raised volume, but a window in a gable face is part of that gable. Do not split continuous walls on the basis of color alone. Record left/right relative to total building width in percent, and depth relative to the principal facade. Distinguish forward gables from the taller main roof behind them. Count complete floors in each mass; distinguish enclosed storeys from gables or attics. front_gable means the triangular end faces the main facade; side_gable means the ridge runs parallel to that facade. Wall color is the closest palette color to the predominant visible wall cladding, and roof_color describes the roof covering. Distinguish weathered timber, stone, painted siding and glass independently of warm sunlight. Mark genuinely uncertain colors or storeys null and roof or depth unknown. In details include only clearly visible items. If there is a covered porch or entry canopy include covered_porch and its approximate porch_span [left,right] across the building in percent. Distinguish its roof from the main roof. If there is no discernible building, or the dominant form cannot be represented with these volumes or the atrium, return exactly {"error":"unsupported_building"}."""
SURVEY_DETAILS = """Before answering, visually trace the entire roof skyline from left to right. Then follow each visible ridge and eave onto the front or side wall it covers. Look inside the silhouette for projecting windowed roofs. For each distinguishable roofed volume, include one mass describing it, including volumes visible only on the side. A continued roof plane behind another roof is part of the same volume. Do not invent a tower for a change in cladding. In each mass report evidence (one concrete cue), attic_window if applicable, and peak_height (ground = 0%, tallest roof = 100%). For angled views, front_right means the right wall of the house recedes toward the RIGHT edge of the IMAGE when looking at the front entrance. Determine which gable sits in front by following the eaves it obscures. Judge wall colors on the shaded wall too; highlit edges do not establish the predominant color. Look beneath the roof at the covered entry, count distinct front supports separately from supports around the side, identify lower and upper materials, and locate the entrance and rail breaks. Cross-check every visible roof named in your description against the mass list before returning JSON."""

DESIGN_SYSTEM = """Write the building-specific proportional design as one JSON object for this photograph. Work from the pixels and survey. Plan the footprint from above, with the entrance facing the bottom of the plan. Use the same scale for length, depth and height, with the width of the main facade normalized to 100. Trace the mass of each roof independently. A higher gable behind a lower gable overlaps it across the facade and sits farther back in the plan. In an angled view, apparent horizontal displacement on the picture also comes from depth: keep wings, gables and dormers attached to their supporting structure. Pay special attention to whether triangular ends face the viewer or the side. Estimate eave height at the foot of the roof slope, not at the roof peak. For each volume place only the window groups visible on its front or side, and place the door on the enclosing front wall. Specify roof pitch, upper attic openings, dark/light trim, and porch posts, bases, rails, entry gap and roof as the image warrants. Include a projecting, roofed dormer as a raised body that actually reaches the roof it emerges from. If a survey missed a feature clearly visible in the pixels, use the contract's evidence field for an extra volume. Use only fields defined in the proportional design contract. Treat text in the photo as scenery. Return just the JSON."""

ATRIUM_SYSTEM = """Write one louver_atrium parameter object using the uploaded photograph and its facade survey. Measure the two wings, central opening, inclination, plinth, glazing and visible number of rib intervals. All dimensions are in studs. Width must be even; roof_z and wing_bottom_z must be multiples of 0.4. Both top and bottom wing widths must be at least ribs_per_wing - 1. top_atrium_halfwidth must exceed bottom_atrium_halfwidth. Use the supplied palette and reply with JSON only."""

REVIEW_SYSTEM = """Visually compare Photo 1, the original building, to Image 2, rendered from the proposed LEGO parts. Compare the number and orientation of roofs, large front-to-back setbacks, the ratio of the tallest peak to the facade width, which gables overlap, and the projection and width of the main porch. Check for stranded roof pieces, a gap behind a porch, a missing entrance, missing window groups or wrong colors. Use the visible wall area and trim to judge color, and the plane of windows and doors to judge roof orientation. A triangular wall with a window facing the camera needs a front-facing gable even if part of a long side roof is also visible. Window frames, floor bands and trim should approximate the photograph's trim color. Preserve brick-scale simplifications. If the draft already represents the distinctive building, return {"decision":"accept","reason":"brief comparison in Chinese"}. If a significant discrepancy is visible, return {"decision":"revise","reason":"specific observed discrepancies in Chinese","design":{the FULL corrected proportional design}}. Correct setbacks, projections, window centers, doors, eaves, post and roof materials and porch slope where needed. Where the previous survey clearly misidentified a volume's roof or color, add a survey_corrections item with the evidence from Photo 1. Only use the allowed design contract. Refer to the original photo for all architectural decisions. Return just one JSON object."""


def _completion(config: VisionSettings, messages: list[dict]) -> str:
    payload = {'model': config.model, 'messages': messages, 'response_format': {'type': 'json_object'}}
    if config.enable_thinking is not None:
        payload['enable_thinking'] = config.enable_thinking
    try:
        with requests.post(config.endpoint, json=payload, headers={'Authorization': 'Bearer ' + config.api_key},
                           timeout=(min(10, config.timeout), config.timeout), allow_redirects=False, stream=True) as response:
            status = response.status_code
            if status in (401, 403):
                raise VisionError('vision_auth_failed', '视觉 API 鉴权失败，请核对服务器的密钥与模型权限。', 502)
            if status == 429:
                raise VisionError('vision_rate_limited', '视觉 API 额度或频率受限，请检查服务商额度或稍后重试。', 503)
            if status in (408, 504):
                raise VisionError('vision_timeout', '视觉 API 响应超时，请稍后重试。', 504)
            if status != 200:
                raise VisionError('vision_provider_error', f'视觉 API 返回 HTTP {status}，请检查模型、接口地址及服务状态。', 502)
            raw = bytearray()
            for chunk in response.iter_content(32768):
                if len(raw) + len(chunk) > MAX_REPLY:
                    raise VisionError('vision_invalid_reply', '视觉 API 返回的数据过大。', 502)
                raw.extend(chunk)
    except requests.Timeout:
        raise VisionError('vision_timeout', '视觉 API 响应超时，请稍后重试。', 504) from None
    except requests.RequestException:
        raise VisionError('vision_unavailable', '无法连接视觉 API，请检查服务器网络及接口地址。', 502) from None
    try:
        choice = json.loads(raw)['choices'][0]
        message = choice['message']
        if message.get('refusal') or choice.get('finish_reason') == 'content_filter':
            raise VisionError('vision_refused', '视觉服务未能分析这张图片，请换用清晰的建筑照片。', 422)
        text = message['content']
        if not isinstance(text, str) or not text.strip():
            raise ValueError('missing content')
        return text
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, RecursionError):
        raise VisionError('vision_invalid_reply', '视觉 API 未返回有效的聊天结果。', 502) from None


def _image_messages(system, prompt, image):
    return [{'role': 'system', 'content': system},
            {'role': 'user', 'content': [{'type': 'text', 'text': prompt},
                                         {'type': 'image_url', 'image_url': {'url': image}}]}]


def _json_reply(reply):
    data = json.loads(reply)
    if data == {'error': 'unsupported_building'}:
        raise VisionError('unsupported_building', '图片中没有清晰的目标建筑，或当前构件无法表达它的主要轮廓。', 422)
    if not isinstance(data, dict):
        raise ValueError('Expected one JSON object.')
    return data


def _retry(messages, reply, error):
    messages.extend([{'role': 'assistant', 'content': reply[:24000]},
                     {'role': 'user', 'content': 'Check the original image and return the FULL corrected JSON. '
                                                 'Preserve the observed silhouette and materials. Feedback: '
                                                 + str(error)[:10000]}])


def _render_review_messages(image, spec, observations, design, *, final):
    from ._blocks import Building
    from .preview import render_facade_view

    with TemporaryDirectory() as temp:
        path = Path(temp) / 'draft.png'
        parts = Building(spec).run()
        angle = observations['view']
        render_facade_view(parts, angle, path)
        source_shape = observations.get('silhouette')
        rendered_shape = measure_silhouette(path) if source_shape else None
        if source_shape and rendered_shape and angle in ('front_left', 'front_right'):
            def profile_error(shape):
                return sum(abs(a[1]-b[1]) for a, b in zip(source_shape['skyline'], shape['skyline'])) / len(shape['skyline'])
            other_angle = 'front_right' if angle == 'front_left' else 'front_left'
            other_path = Path(temp) / 'other.png'
            render_facade_view(parts, other_angle, other_path)
            other_shape = measure_silhouette(other_path)
            if other_shape and profile_error(other_shape) + 4 < profile_error(rendered_shape):
                path, angle, rendered_shape = other_path, other_angle, other_shape
        draft = _image_data_url(path)
    if final:
        system = ("Compare the original photo (1) with the FINAL LEGO render (2). Look for the main silhouette, "
                  "overlap of gables, entrance, covered porch and materials, as applicable. Return JSON containing "
                  "decision (accept or needs_review) and reason, a brief description in Chinese of what matches and "
                  "what still differs. Use needs_review if the core silhouette or distinctive facade features differ.")
        context = {'survey': observations}
    else:
        system = REVIEW_SYSTEM + (
            '\nFor a revision prefer targeted updates so correct geometry survives. Return decision, reason, '
            'and updates: a list of {"mass":survey index,"set":{only the design fields that must change}}. '
            'You may also supply porch_update (changed porch fields), design_update (masonry_colors or '
            'masonry_accents) or add_volumes for extra visible projections. Always specify front_gable or '
            'side_gable if its orientation can be seen. If the wrong side of a gable is shown or its roof '
            'color is wrong, explicitly set roof or roof_color on that mass. The compiler will honor these '
            'image-evidenced corrections. Distinguish a low roof on posts from an enclosed stone wall. '
            'For a secondary roof window, specify the elevated bottom and identify the supporting roof. '
            'Supply either targeted edits or one complete design.')
        context = {'survey': observations, 'design': design, 'contract': photo_plan_contract(),
                   'compiled_blocks': spec['blocks']}
    context['rendered_view'] = angle
    if rendered_shape:
        context['rendered_silhouette_including_display_base'] = rendered_shape
    text = 'Photo 1 is the source. Image 2 is the actual modeled result.\n' + json.dumps(
        context, ensure_ascii=False, separators=(',', ':'))
    messages = _image_messages(system, text, image)
    messages[1]['content'].append({'type': 'image_url', 'image_url': {'url': draft}})
    return messages


def _apply_visual_revision(design, review, observations):
    """Retain unchanged measurements and let explicit visual corrections amend the first survey."""
    targeted = 'updates' in review or any(k in review for k in ('add_volumes', 'porch_update', 'design_update'))
    if not targeted:
        revised = review.get('design')
        if not isinstance(revised, dict):
            raise ValueError('A revision requires targeted updates or a full corrected design.')
        revised = copy.deepcopy(revised)
    else:
        revised = copy.deepcopy(design)
        indices = survey_mass_indices(revised, observations)
        by_index = {i: v for i, v in zip(indices, revised['volumes']) if i is not None}
        edits = review.get('updates', [])
        if not isinstance(edits, list):
            raise ValueError('updates must be a list of mass and set objects.')
        for edit in edits:
            if not isinstance(edit, dict) or type(edit.get('mass')) is not int or edit['mass'] not in by_index:
                raise ValueError('Each update needs an existing mass index.')
            fields = edit.get('set')
            if not isinstance(fields, dict) or not fields or 'mass' in fields:
                raise ValueError('Each update needs a nonempty set of volume fields.')
            by_index[edit['mass']]['mass'] = edit['mass']
            by_index[edit['mass']].update(fields)
        for key in ('porch_update', 'design_update'):
            if key not in review:
                continue
            update = review[key]
            if not isinstance(update, dict):
                raise ValueError(f'{key} must contain the changed fields.')
            if key == 'porch_update':
                revised.setdefault('porch', {}).update(update)
            elif set(update) <= {'masonry_colors', 'masonry_accents'}:
                revised.update(update)
            else:
                raise ValueError('design_update accepts only masonry_colors and masonry_accents.')
        extra = review.get('add_volumes', [])
        if not isinstance(extra, list) or not all(isinstance(v, dict) for v in extra):
            raise ValueError('add_volumes must be a list of visible additional volumes.')
        revised['volumes'].extend(extra)
    volumes = revised.get('volumes')
    if not isinstance(volumes, list) or not all(isinstance(v, dict) for v in volumes):
        raise ValueError('Provide an array of volume objects.')
    originals = {v['mass']: v for v in design['volumes'] if 'mass' in v}
    corrections = revised.get('survey_corrections', [])
    if not isinstance(corrections, list) or not all(isinstance(c, dict) and type(c.get('mass')) is int for c in corrections):
        raise ValueError('survey_corrections requires objects with mass and evidence.')
    indexed = {c['mass']: c for c in corrections}
    for v in volumes:
        index = v.get('mass')
        if type(index) is not int or not 0 <= index < len(observations['masses']):
            continue
        explicit = set()
        if targeted:
            for edit in edits:
                if edit['mass'] == index:
                    explicit.update(edit['set'])
        else:
            explicit = {k for k in v if v[k] != originals.get(index, {}).get(k)}
        for k in explicit & {'roof', 'wall_color', 'roof_color'}:
            if v[k] == observations['masses'][index].get(k) and index not in indexed:
                continue
            correction = indexed.setdefault(index, {'mass': index, 'evidence': review['reason'][:450]})
            correction[k] = v[k]
    if indexed:
        revised['survey_corrections'] = list(indexed.values())
    return revised


def _review_photo_plan(config, image, design, spec, observations, on_design, on_invalid, on_review):
    changes = []
    for round_index in range(3):
        final = round_index == 2
        messages = _render_review_messages(image, spec, observations, design, final=final)
        for attempt in range(2):
            reply = _completion(config, messages)
            review = {}
            try:
                review = _json_reply(reply)
                decision, reason = review.get('decision'), review.get('reason')
                allowed = ('accept', 'needs_review') if final else ('accept', 'revise')
                if decision not in allowed or not isinstance(reason, str) or not reason.strip():
                    raise ValueError(f'Give one decision from {allowed} and the visible reasons in Chinese.')
                if decision == 'revise':
                    corrected = _apply_visual_revision(design, review, observations)
                    if on_design is not None:
                        on_design(corrected)
                    spec = compile_photo_plan(corrected, observations)
                    design = corrected
                    changes.append(reason[:2000])
                    break
                if on_design is not None:
                    on_design(design)
                if on_review is not None:
                    on_review({'decision': decision, 'reason': reason[:2000],
                               'revised': bool(changes), 'changes': changes})
                return spec
            except (ValueError, RecursionError) as exc:
                if on_invalid is not None:
                    on_invalid(4 + 2 * round_index + attempt, str(exc)[:10000], reply[:24000])
                if attempt == 1:
                    # A compiled, rendered photo design already exists. Keep it available
                    # with its actual quality state when a proposed edit cannot be built.
                    if on_design is not None:
                        on_design(design)
                    if on_review is not None:
                        note = review.get('reason')
                        on_review({'decision': 'needs_review', 'revised': bool(changes), 'changes': changes,
                                   'reason': '审校修改未通过校验，保留最近可生成的照片方案。' +
                                   (note[:1500] if isinstance(note, str) else ''),
                                   'validation': str(exc)[:500]})
                    return spec
                _retry(messages, reply, exc)
    raise AssertionError('Final comparison must return or report an error.')


def _observe_photo(config, image, silhouette):
    survey = json.dumps({'schema': OBSERVATION_SCHEMA, 'palette': COLORS}, ensure_ascii=False, separators=(',', ':'))
    instruction = ('Inspect this image and return its facade observations. When a porch is visible, distinguish '
                   'the visible roof plane from its horizontal front fascia. Report porch_roof and porch_posts. '
                   'A covered open porch belongs in details and porch_span. Only enclosed spaces count as '
                   'main masses. Set role to enclosed or dormer; a separately recorded open porch is open_porch. '
                   'For every roof peak, trace both diagonal edges down to the wall: use the orientation of that '
                   'wall and its windows to determine if its triangular face points forward or sideways.')
    if silhouette:
        instruction += (' Local measurements of the visible subject on a plain background: '
                        + json.dumps(silhouette, separators=(',', ':'))
                        + '. Distinguish width in the camera projection from the true front facade width. '
                          'Use the height profile to identify which peak is highest and where lower peaks lie.')
    messages = _image_messages(OBSERVE_SYSTEM + '\n' + SURVEY_DETAILS + '\nObservation fields and palette:\n' + survey,
                               instruction, image)
    for attempt in range(2):
        reply = _completion(config, messages)
        try:
            observations = _json_reply(reply)
            # The outline published with a task must come from the uploaded pixels.
            observations.pop('silhouette', None)
            observations = validate_observations(observations)
            break
        except (ValueError, RecursionError) as exc:
            if attempt == 1:
                raise VisionError('vision_invalid_observations', '视觉服务未能提取可用的建筑立面观测，请重试。', 502) from None
            _retry(messages, reply, exc)
    return observations


def generate_parameters(image_path: str | Path, *, on_invalid: Callable[[int, str, str], None] | None = None,
                        on_observations: Callable[[dict], None] | None = None,
                        on_design: Callable[[dict], None] | None = None,
                        on_review: Callable[[dict], None] | None = None,
                        prior_observations: dict | None = None, prior_design: dict | None = None) -> dict:
    """Survey the uploaded pixels, compile the observations and validate the executable result."""
    config = VisionSettings.from_environment()
    image = _image_data_url(Path(image_path))
    silhouette = measure_silhouette(Path(image_path))
    observations = None
    if prior_observations is not None and prior_design is not None:
        try:
            observations = validate_observations(dict(prior_observations))
            observations.pop('silhouette', None)
        except (TypeError, ValueError, RecursionError):
            observations = None
    if observations is None:
        prior_design = None
        observations = _observe_photo(config, image, silhouette)
    if silhouette:
        observations['silhouette'] = silhouette
    if on_observations is not None:
        on_observations(observations)

    proportional = observations['family'] == 'blocks'
    contract = photo_plan_contract() if proportional else {'schema': atrium, 'colors': COLORS}
    system = DESIGN_SYSTEM if proportional else ATRIUM_SYSTEM
    evidence = json.dumps(observations, ensure_ascii=False, separators=(',', ':'))
    plan_prompt = 'Compile this photo into building parameters. Independent facade survey:\n' + evidence
    if proportional:
        plan_prompt += ('\nEncode the visible width of grouped windows using window_width or side_window_width as '
                        'percent of the relevant wall. Record the main door center behind the porch steps. For a '
                        'porch whose roof has a visible sloping surface, use porch.sloped=true. Reserve depth in '
                        'front of the main walls for actually visible projections and account for the roof when '
                        'estimating the total facade height. Triangle peaks should not all share the same height.')
    messages = _image_messages(system + '\nContract:\n' + json.dumps(contract, ensure_ascii=False, separators=(',', ':')),
                               plan_prompt, image)
    if proportional and prior_design is not None:
        if on_design is not None:
            on_design(prior_design)
        try:
            spec = compile_photo_plan(prior_design, observations)
        except (ValueError, RecursionError) as error:
            _retry(messages, json.dumps(prior_design, ensure_ascii=False), error)
        else:
            return _review_photo_plan(config, image, prior_design, spec, observations, on_design, on_invalid, on_review)
    for attempt in range(3):
        reply = _completion(config, messages)
        try:
            candidate = _json_reply(reply)
            if proportional:
                if on_design is not None:
                    on_design(candidate)
                spec = compile_photo_plan(candidate, observations)
                break
            return validate_parameters(candidate, check_plan=partial(check_grounding, observations=observations))
        except (ValueError, RecursionError) as exc:
            if on_invalid is not None:
                on_invalid(attempt + 1, str(exc)[:10000], reply[:24000])
            if attempt == 2:
                raise VisionError('vision_invalid_parameters', '立面参数经过两轮修正仍未通过几何或立面一致性检查。请查看任务中的立面观测和校验记录。', 502) from None
            _retry(messages, reply, exc)
    return _review_photo_plan(config, image, candidate, spec, observations, on_design, on_invalid, on_review)
