"""Track large folders that tools download: language versions, browsers and AI models."""

from aftermath.collectors.folders import matching, short_name
from aftermath.models import Item

_PATTERNS = (
    # Versions of languages
    "~/.nvm/versions/node/*",
    "~/.local/share/fnm/node-versions/*",
    "~/Library/Application Support/fnm/node-versions/*",
    "~/.volta/tools/image/node/*",
    "~/.pyenv/versions/*",
    "~/.local/share/uv/python/*",
    "~/.conda/envs/*",
    "~/miniconda3/envs/*",
    "~/anaconda3/envs/*",
    "~/miniforge3/envs/*",
    "~/.rbenv/versions/*",
    "~/.rvm/rubies/*",
    "~/.rustup/toolchains/*",
    "~/.sdkman/candidates/*/*",
    "~/Library/Java/JavaVirtualMachines/*",
    "~/.goenv/versions/*",
    "~/sdk/go*",  # golang.org/dl
    "~/.dotnet/sdk/*",
    "~/.asdf/installs/*/*",
    "~/.local/share/mise/installs/*/*",
    # Browsers for tests
    "~/.cache/ms-playwright/*",
    "~/Library/Caches/ms-playwright/*",
    "~/.cache/puppeteer/*/*",
    # AI models
    "~/.cache/huggingface/hub/*--*",
    "~/.ollama/models/manifests/*/*/*/*",
)


def collect() -> dict[str, Item]:
    # A link, such as "22" next to "22.1.0", takes no space.
    found = [path for pattern in _PATTERNS for path in matching(pattern) if not path.is_symlink()]
    return {short_name(path): {} for path in found}
