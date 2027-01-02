"""
Unit tests for rendering judge prompt templates from strings.
"""

import pytest
from jinja2.sandbox import ImmutableSandboxedEnvironment

from src.common.prompts import template_loader
from src.common.prompts.template_loader import (
    PromptRenderError,
    PromptTemplateLoader,
    escape_template_text,
)
from src.rubric.services.prompt_files import load_prompt_template_text
from src.rubric.services.premade_rubrics import PREMADE_RUBRIC_TEMPLATES
from src.rubric.services.rubric_augmenter import build_fallback_judge_prompt


def _python_internals_template(marker_path: str) -> str:
    """Return a template that tries to run a shell command through Python internals."""
    return (
        "{{ Question }}{{ Answer }}"
        f"{{{{ cycler.__init__.__globals__.os.system('touch {marker_path}') }}}}"
    )


@pytest.mark.unit
class TestRenderFromString:
    """Tests for PromptTemplateLoader.render_from_string."""

    def test_judge_prompt_with_placeholders_renders_text(self):
        """A prompt that uses the documented placeholders renders the values."""
        loader = PromptTemplateLoader()
        template = (
            "Evaluate the response.\n\n"
            "**User Question:**\n{{ Question }}\n\n"
            "**Chatbot Response:**\n{{Answer}}\n"
        )

        rendered = loader.render_from_string(
            template,
            Question="How do I renew my licence?",
            Answer="Use the online portal.",
        )

        assert rendered == (
            "Evaluate the response.\n\n"
            "**User Question:**\nHow do I renew my licence?\n\n"
            "**Chatbot Response:**\nUse the online portal."
        )

    def test_unknown_placeholder_renders_empty(self):
        """A placeholder for a variable that is not given renders as empty text."""
        loader = PromptTemplateLoader()

        assert loader.render_from_string("A{{ missing }}B", Question="q") == "AB"

    def test_inserted_values_are_not_rendered_again(self):
        """Placeholder syntax inside a value appears in the output as written."""
        loader = PromptTemplateLoader()

        rendered = loader.render_from_string(
            "{{ Question }} / {{ Answer }}",
            Question="q",
            Answer="{{ Question }} {% if x %}",
        )

        assert rendered == "q / {{ Question }} {% if x %}"

    @pytest.mark.parametrize(
        "template",
        [
            "{% for opt in rubric_options %}- {{ opt.option }}\n{% endfor %}",
            "{% if kb_documents %}KB{% endif %}{# note #}",
            "{{ 'a' * 1000 }}",
            "{{ rubric_options.append({'option': 'Extra'}) }}",
            "{% if %}",
        ],
    )
    def test_template_logic_is_not_run(self, template):
        """Statements, comments and expressions stay in the output as plain text."""
        loader = PromptTemplateLoader()
        options = [{"option": "Good"}]

        rendered = loader.render_from_string(
            template, rubric_options=options, kb_documents="doc"
        )

        assert rendered == template
        assert options == [{"option": "Good"}]

    def test_prompt_cannot_access_python_internals(self, tmp_path):
        """A template that reaches for Python internals runs nothing."""
        loader = PromptTemplateLoader()
        marker = tmp_path / "marker"
        template = _python_internals_template(str(marker))

        rendered = loader.render_from_string(template, Question="q", Answer="a")

        assert rendered == "qa" + template.removeprefix("{{ Question }}{{ Answer }}")
        assert not marker.exists()

    def test_rendered_prompt_over_limit_raises_render_error(self, monkeypatch):
        """A prompt longer than the limit raises PromptRenderError."""
        monkeypatch.setattr(template_loader, "MAX_RENDERED_PROMPT_CHARS", 100)
        loader = PromptTemplateLoader()

        assert len(loader.render_from_string("{{ x }}", x="a" * 100)) == 100
        with pytest.raises(PromptRenderError):
            loader.render_from_string("{{ x }}{{ x }}", x="a" * 60)

    @pytest.mark.parametrize(
        "template_name",
        sorted({r["judge_prompt_path"] for r in PREMADE_RUBRIC_TEMPLATES.values() if r.get("judge_prompt_path")}),
    )
    def test_preset_prompt_renders_as_with_jinja(self, template_name):
        """Each preset judge prompt renders the same text as the Jinja2 sandbox."""
        template = load_prompt_template_text(template_name)
        variables = {
            "Question": "QTEXT",
            "Answer": "ATEXT",
            "question_text": "QTEXT",
            "answer_text": "ATEXT",
            "claim_text": "CTEXT",
            "kb_documents": "KTEXT",
            "rubric_name": "NAME",
            "rubric_criteria": "CRITERIA",
            "rubric_options": [{"option": "Good", "description": "d"}],
        }
        jinja_env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)

        rendered = PromptTemplateLoader().render_from_string(template, **variables)

        assert rendered == jinja_env.from_string(template).render(**variables)


@pytest.mark.unit
class TestEscapeTemplateText:
    """Tests for escape_template_text."""

    @pytest.mark.parametrize(
        "text",
        [
            "Plain criteria",
            "Use {{ Question }} literally",
            "{% raw %}{% endraw %} and {# note #}",
            "{{{ nested }}}",
            "Single { brace } stays",
        ],
    )
    def test_escaped_text_renders_back_to_input(self, text):
        """Escaped text renders to the same text."""
        loader = PromptTemplateLoader()

        assert loader.render_from_string(escape_template_text(text)) == text


@pytest.mark.unit
class TestFallbackJudgePrompt:
    """Tests for build_fallback_judge_prompt."""

    def test_fallback_prompt_renders_rubric_text_as_plain_text(self, tmp_path):
        """Rubric name, criteria and options appear as written and are not run."""
        loader = PromptTemplateLoader()
        marker = tmp_path / "marker"
        criteria = _python_internals_template(str(marker))
        options = [
            {"option": "{{ Answer }}", "description": "{% if true %}yes{% endif %}"},
            {"option": "Bad", "description": "Not good"},
        ]

        template = build_fallback_judge_prompt("Clarity {{ x }}", criteria, options, "Bad")
        rendered = loader.render_from_string(template, Question="QTEXT", Answer="ATEXT")

        assert not marker.exists()
        assert "**Clarity {{ x }}**" in rendered
        assert f"**Criteria:** {criteria}" in rendered
        assert "- **{{ Answer }}**: {% if true %}yes{% endif %}" in rendered
        assert "**User Question:**\nQTEXT" in rendered
        assert "**Chatbot Response:**\nATEXT" in rendered

    def test_fallback_prompt_without_template_syntax_is_unchanged(self):
        """Plain rubric text is placed in the prompt without changes."""
        template = build_fallback_judge_prompt(
            "Tone",
            "Is the tone right?",
            [{"option": "Good", "description": "Right tone"}],
            "Good",
        )

        assert "Your sole focus is **Tone**" in template
        assert "**Criteria:** Is the tone right?" in template
        assert "- **Good**: Right tone" in template
        assert "{{ Question }}" in template
        assert "{{ Answer }}" in template
