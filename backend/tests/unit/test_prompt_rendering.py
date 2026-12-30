"""
Unit tests for rendering judge prompt templates from strings.
"""

import pytest

from src.common.prompts.template_loader import (
    PromptRenderError,
    PromptTemplateLoader,
    escape_template_text,
)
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
            "**Chatbot Response:**\n{{ Answer }}\n"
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

    def test_prompt_can_use_loops_and_conditions(self):
        """Normal Jinja2 statements over the given variables still work."""
        loader = PromptTemplateLoader()
        template = (
            "{% for opt in rubric_options %}- {{ opt.option }}\n{% endfor %}"
            "{% if kb_documents %}KB: {{ kb_documents }}{% endif %}"
        )

        rendered = loader.render_from_string(
            template,
            rubric_options=[{"option": "Good"}, {"option": "Bad"}],
            kb_documents="doc text",
        )

        assert rendered == "- Good\n- Bad\nKB: doc text"

    def test_prompt_cannot_access_python_internals(self, tmp_path):
        """A template that reaches for Python internals is rejected and runs nothing."""
        loader = PromptTemplateLoader()
        marker = tmp_path / "marker"

        with pytest.raises(PromptRenderError):
            loader.render_from_string(
                _python_internals_template(str(marker)),
                Question="q",
                Answer="a",
            )

        assert not marker.exists()

    def test_prompt_cannot_change_given_variables(self):
        """A template cannot call methods that change the objects it receives."""
        loader = PromptTemplateLoader()
        options = [{"option": "Good"}]

        with pytest.raises(PromptRenderError):
            loader.render_from_string(
                "{{ rubric_options.append({'option': 'Extra'}) }}",
                rubric_options=options,
            )

        assert options == [{"option": "Good"}]

    def test_prompt_with_syntax_error_raises_render_error(self):
        """A template with invalid syntax raises PromptRenderError."""
        loader = PromptTemplateLoader()

        with pytest.raises(PromptRenderError):
            loader.render_from_string("{% if %}", Question="q")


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
