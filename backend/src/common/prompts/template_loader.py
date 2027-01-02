"""
Prompt template loader with variable substitution.

Loads .md prompt templates from files and renders them with Jinja2. Renders
prompt text that a user can edit with plain placeholder substitution.
"""

import logging
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, Template, TemplateNotFound

from src.common.limits import MAX_RENDERED_PROMPT_CHARS

logger = logging.getLogger(__name__)

# "{{ name }}" inserts a variable. '{{ "{" }}' inserts one "{" (made by
# escape_template_text). All other text stays as written.
_PLACEHOLDER_PATTERN = re.compile(r'\{\{\s*(?:(?P<name>[A-Za-z_][A-Za-z0-9_]*)|"(?P<brace>\{)")\s*\}\}')


class PromptRenderError(ValueError):
    """Raised when a prompt template from a string cannot be rendered."""

def _raise_if_too_long(length: int) -> None:
    """
    Stop rendering when the rendered prompt gets too long.

    Args:
        length: Number of characters rendered so far.

    Raises:
        PromptRenderError: If length is more than MAX_RENDERED_PROMPT_CHARS.
    """
    if length > MAX_RENDERED_PROMPT_CHARS:
        raise PromptRenderError(
            f"Rendered prompt is longer than {MAX_RENDERED_PROMPT_CHARS:,} characters."
        )

class PromptTemplateLoader:
    """Loader for prompt templates with variable substitution."""

    def __init__(self, templates_dir: str = None):
        """
        Initialize template loader.

        Args:
            templates_dir: Directory containing prompt templates.
                          Defaults to src/common/prompts/templates/
        """
        if templates_dir is None:
            # Default to templates directory relative to this file
            current_dir = Path(__file__).parent
            templates_dir = str(current_dir / "templates")

        self.templates_dir = templates_dir
        self.env = Environment(
            loader=FileSystemLoader(templates_dir),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        logger.debug(f"PromptTemplateLoader initialized with dir: {templates_dir}")

    def load_template(self, template_name: str) -> Template:
        """
        Load a template by name.

        Args:
            template_name: Name of template file (e.g., "persona_generation.md")

        Returns:
            Jinja2 Template object

        Raises:
            TemplateNotFound: If template file doesn't exist
        """
        try:
            template = self.env.get_template(template_name)
            logger.debug(f"Loaded template: {template_name}")
            return template
        except TemplateNotFound:
            logger.error(f"Template not found: {template_name}")
            raise

    def render(self, template_name: str, **variables) -> str:
        """
        Load and render a template with variables.

        Args:
            template_name: Name of template file
            **variables: Variables to substitute in template

        Returns:
            Rendered prompt string

        Example:
            >>> loader = PromptTemplateLoader()
            >>> prompt = loader.render(
            ...     "persona_generation.md",
            ...     target_name="RAI Bot",
            ...     purpose="Provide responsible AI guidance",
            ...     target_persona_count=5
            ... )
        """
        template = self.load_template(template_name)
        rendered = template.render(**variables)
        logger.debug(f"Rendered template: {template_name} ({len(rendered)} chars)")
        return rendered

    def render_from_string(self, template_string: str, **variables: Any) -> str:
        """
        Render prompt text with plain placeholder substitution.

        Use this for prompt text that a user can edit or that an LLM wrote.
        Each "{{ name }}" is replaced with the value of that variable, or with
        empty text if the variable is not given. Other text, including Jinja2
        statements, comments and expressions, stays as written and never runs.
        Inserted values are not scanned again. As in Jinja2, one trailing
        newline is removed.

        Args:
            template_string: Prompt text with "{{ name }}" placeholders.
            **variables: Values for the placeholders.

        Returns:
            Rendered prompt string.

        Raises:
            PromptRenderError: If the rendered prompt would be longer than
                MAX_RENDERED_PROMPT_CHARS.
        """
        source = template_string.removesuffix("\n")
        parts: list[str] = []
        length = 0
        position = 0
        for match in _PLACEHOLDER_PATTERN.finditer(source):
            name = match.group("name")
            value = "{" if name is None else str(variables.get(name, ""))
            parts += (source[position:match.start()], value)
            length += match.start() - position + len(value)
            position = match.end()
            _raise_if_too_long(length)
        parts.append(source[position:])
        _raise_if_too_long(length + len(source) - position)
        return "".join(parts)

    def list_templates(self) -> list[str]:
        """
        List all available templates in the templates directory.

        Returns:
            List of template filenames
        """
        templates_path = Path(self.templates_dir)
        if not templates_path.exists():
            return []

        return [
            f.name
            for f in templates_path.iterdir()
            if f.is_file() and f.suffix in [".md", ".txt"]
        ]


def escape_template_text(text: str) -> str:
    """
    Make text safe to put into prompt text for render_from_string.

    Each "{" that starts "{{", "{%" or "{#" is replaced with '{{ "{" }}',
    which renders as "{". The rendered result is the same as the input text,
    and no placeholder in the text is replaced.

    Args:
        text: Plain text, such as a rubric name or criteria.

    Returns:
        Text that renders back to the input.
    """
    return re.sub(r"\{(?=[{%#])", '{{ "{" }}', text)


# Global instance for convenience
_default_loader = None


def get_loader() -> PromptTemplateLoader:
    """Get the default global template loader instance."""
    global _default_loader
    if _default_loader is None:
        _default_loader = PromptTemplateLoader()
    return _default_loader


def render_template(template_name: str, **variables) -> str:
    """
    Convenience function to render a template using the default loader.

    Args:
        template_name: Name of template file
        **variables: Variables to substitute

    Returns:
        Rendered prompt string
    """
    loader = get_loader()
    return loader.render(template_name, **variables)
