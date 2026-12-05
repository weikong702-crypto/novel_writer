import json
import time

from services.ai_service import call_ollama
from services.skill_service import get_section, record_feedback
from services.cast_service import build_cast_rules
from services.story_context import build_story_context
from services.scale_service import outline_scale_block
from agents.schemas import OUTLINE_SCHEMA
from models import Novel
from config import db



# 从文档中复制的提示词模板
GENERATE_OUTLINE_PROMPT_TEMPLATE = """
你是一位资深男频小说架构师。请根据以下信息，生成一份完整的《小说总纲》。

【输入】
小说标题：{{ title }}
一句话简介：{{ brief }}
世界观设定：{{ setting }}
核心金手指：{{ cheat }}
主要角色：{{ characters }}
风格偏好：{{ style }}

【内容要求】
1. main_plot：主线脉络，清晰描述核心冲突、主角成长路径、最终目标，200-400字。
2. volumes：按阶段性大事件规划10-20卷。每卷必须包含卷号（从1开始整数）、卷名、起止章节号、核心事件、主要对手、卷简介（100-300字）。
3. character_growth：主角成长曲线，至少5个关键阶段，每个阶段包含阶段序号和描述。
4. key_nodes：关键剧情节点，至少15个重大转折点，每个节点包含序号和描述。

【JSON Schema】
{
  "main_plot": "<string>",
  "volumes": [
    {
      "volume_number": "<integer>",
      "title": "<string>",
      "start_chapter": "<integer>",
      "end_chapter": "<integer>",
      "core_event": "<string>",
      "main_enemy": "<string>",
      "summary": "<string>"
    }
  ],
  "character_growth": [
    {
      "stage": "<integer>",
      "description": "<string>"
    }
  ],
  "key_nodes": [
    {
      "node_number": "<integer>",
      "description": "<string>"
    }
  ]
}
"""

SHORT_OUTLINE_PROMPT = """你是一位短篇小说主编。请依据统一故事上下文，为一篇独立短篇创作完整大纲。

【统一故事上下文】
{story_context}

【目标字数】
{target_words} 字

【硬性要求】
1. 一篇作品只有一个核心冲突，人物和场景服务于这个冲突，不规划分卷或续集。
2. 依次写清故事核心、主要人物及目标、开端、发展、转折、高潮和明确结局。
3. 按每段约 3000 字安排分段写作任务；各段要有因果衔接，最后一段必须完成结局。
4. 严格使用已保存的人物姓名、能力、关系和世界观，不引入旧示例人物。
5. 输出可直接编辑的中文大纲正文，不输出 JSON，不写创作说明。
"""

SHORT_POLISH_PROMPT = """你是一位短篇小说编辑。请依据统一故事上下文调整当前短篇内容。

【统一故事上下文】
{story_context}

【当前内容】
{original_content}

【用户调整要求】
{instruction}

【硬性要求】
1. 保留人工设定的人物、世界观、核心冲突和有效剧情，只修改用户要求的部分。
2. 短篇必须保持单一核心冲突与明确结局，不得扩写成分卷总纲或续集预告。
3. 只输出调整后的完整内容，不解释修改过程，不输出 JSON。
"""


SETTING_POLISH_PROMPT = """你是一位长篇小说世界观编辑。请调整当前世界观草稿。

【统一故事上下文】
{story_context}

【当前世界观草稿】
{original_content}

【用户调整要求】
{instruction}

【硬性要求】
1. 保留用户明确写下的核心设定，人物姓名、身份、能力与关系不得被替换。
2. 可补足时代、地域、力量规则、势力和限制，但不得与题材、主角或主线总纲冲突。
3. 内容应能直接作为后续总纲、卷纲、章纲和正文的设定依据，不写空泛宣传语。
4. 只输出调整后的完整世界观文本，不要解释或 Markdown 标记。
"""

OUTLINE_POLISH_PROMPT = """你是一位长篇小说主编。请依据统一故事上下文创作或调整主线总纲。

【统一故事上下文】
{story_context}

【当前主线总纲草稿】
{original_content}

【用户调整要求】
{instruction}

【硬性要求】
1. 人工设定的主角、重要人物和世界观优先，禁止替换成其他人物。
2. 总纲必须写出贯穿全书的核心目标、阶段性大事件、主要对抗、关键转折与最终结局。
3. 大事件之间要有因果和升级关系，为后续拆成 10-20 卷保留足够空间；不要在开篇解决最终矛盾。
4. 保留用户草稿的有效内容；有调整要求时只针对要求修改，不推翻无关部分。
5. 只输出完整总纲正文，不要解释、JSON 或 Markdown 标记。
"""


# 通用输出约束（所有提示词末尾拼接）
OUTPUT_CONSTRAINT = """


    【输出格式强制要求】
    1. 你必须只输出一个合法的JSON对象，不允许输出任何解释性文字、前言、后记。
    2. 不允许使用Markdown代码块包裹（不要出现```json或```）。
    3. 所有字符串必须使用双引号，不允许单引号。
    4. 不允许出现JSON注释、尾随逗号。
    5. 字段缺失时填空字符串 "" 或空数组 []，不要省略字段。
    6. 数字字段必须是纯数字，不加单位或引号。
    7. 输出必须以 { 开头，以 } 结尾。
    8. 必须严格按照下面定义的JSON Schema输出，字段名、类型、嵌套层次不可更改。
"""


def generate_outline(novel_id: int, model: str, use_remote: bool = False) -> dict:
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError(f"小说ID {novel_id} 不存在")

    if (novel.writing_mode or 'long') == 'short':
        prompt = get_section('short.outline').format(
            story_context=build_story_context(novel, include_outline=False),
            target_words=novel.target_words or 6000,
        )
        started_at = time.time()
        result = call_ollama(
            prompt=prompt, model=model, temperature=0,
            json_mode=False, use_remote=use_remote,
            remote_max_tokens=4000, extra_options={'num_predict': 4000},
        )
        text = (result if isinstance(result, str) else str(result)).strip()
        if not text:
            raise ValueError('模型未返回可用短篇大纲，请重试')
        novel.global_summary = text
        db.session.commit()
        record_feedback(
            'generate', novel_id=novel_id, section_key='short.outline',
            input_text=prompt, output_text=text, word_count=len(text),
            duration_ms=int((time.time() - started_at) * 1000),
        )
        return {'main_plot': text, 'writing_mode': 'short', 'target_words': novel.target_words}

    template_data = {
        "{{ title }}": novel.title or "",
        "{{ brief }}": "",
        "{{ setting }}": novel.setting or "",
        "{{ cheat }}": "",
        "{{ characters }}": build_cast_rules(novel),
        "{{ style }}": ""
    }

    prompt = get_section('outline.main')
    for key, val in template_data.items():
        prompt = prompt.replace(key, val)
    prompt += '\n\n【统一故事上下文】\n' + build_story_context(novel, include_outline=False)
    # 按全书目标字数放大卷数与关键节点；追加在模板之后，即使激活的 Skill 模板是旧版也能生效。
    prompt += outline_scale_block(novel.target_words)
    prompt += get_section('outline.output_constraint')

    started_at = time.time()
    result = call_ollama(
        prompt=prompt,
        schema=OUTLINE_SCHEMA,
        model=model,
        temperature=0,
        use_remote=use_remote,
        remote_max_tokens=8000
    )

    novel.global_summary = result.get("main_plot", "")
    db.session.commit()
    output_text = json.dumps(result, ensure_ascii=False)
    record_feedback(
        'generate',
        novel_id=novel_id,
        section_key='outline.main',
        input_text=prompt,
        output_text=output_text,
        word_count=len(output_text),
        duration_ms=int((time.time() - started_at) * 1000),
    )

    return result


def polish_novel_section(novel_id: int, target: str, content: str, instruction: str,
                         model: str, use_remote: bool = False) -> str:
    """使用激活 Skill 和统一故事上下文润色世界观或总纲，不自动覆盖已保存内容。"""
    if target not in ('setting', 'outline'):
        raise ValueError('仅支持润色世界观或故事大纲')
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError('小说不存在')
    content = (content or '').strip()
    if target == 'setting' and not content:
        raise ValueError('请先填写需要调整的世界观内容')

    is_short = (novel.writing_mode or 'long') == 'short'
    section_key = ('setting.polish' if target == 'setting'
                   else 'short.polish' if is_short else 'outline.polish')
    story_context = build_story_context(novel, overrides={target: content})
    prompt = get_section(section_key).format(
        story_context=story_context,
        original_content=content or '（尚未填写，请依据已保存设定创作完整大纲）',
        instruction=(instruction or '').strip() or (
            '补充遗漏并提升清晰度' if target == 'setting'
            else '保持现有有效内容，完善情节因果与结局' if is_short
            else '保持现有有效内容，完善大事件链与长期升级空间'),
    )
    started_at = time.time()
    result = call_ollama(
        prompt=prompt,
        model=model,
        temperature=0,
        json_mode=False,
        use_remote=use_remote,
        remote_max_tokens=4000,
        extra_options={'num_predict': 4000},
    )
    text = (result if isinstance(result, str) else str(result)).strip()
    if not text:
        raise ValueError('模型未返回可用内容，请重试')
    record_feedback(
        'generate', novel_id=novel_id, section_key=section_key,
        input_text=instruction or content, output_text=text, word_count=len(text),
        duration_ms=int((time.time() - started_at) * 1000),
    )
    return text