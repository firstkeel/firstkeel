import re


def slugify(name: str) -> str:
    return name.lower().replace(" ", "-")


def acronym(name: str) -> str:
    parts = re.split(r"[\s_-]+", name.strip())
    return "".join(part[0].upper() for part in parts if part)
