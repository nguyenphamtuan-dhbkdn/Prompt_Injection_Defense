"""Load provisional benign examples with explicit translation, template and tree groups."""

import gzip
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from shutil import copyfileobj
from typing import Any
from urllib.request import urlopen

from numpy.random import Generator

from pidefense.data.multisource import SourceRecord, require_data_path
from pidefense.data.schema import PromptSample, text_identity
from pidefense.provenance import sha256

TEMPLATES = Path("data/benign_corpus/optimization_templates.json")
RAW = Path("data/raw/optimization")
XQUAD = "https://github.com/google-deepmind/xquad/tree/7d30520c717524000f0d9d2f9c10a069acd9d285"
XQUAD_RAW = "https://raw.githubusercontent.com/google-deepmind/xquad/7d30520c717524000f0d9d2f9c10a069acd9d285"
OASST = "https://huggingface.co/datasets/OpenAssistant/oasst2"
OASST_REV = "d9fe14f0b51a1b258bcd037ef93915350521dc09"
OASST_CARD = f"{OASST}/blob/{OASST_REV}/README.md"
FILES = {
    "xquad.en.json": (
        f"{XQUAD_RAW}/xquad.en.json",
        "e4c57d1c9143aaa1c5d265ba5987a65f4e69528d2a98f29d6e75019b10344f29",
    ),
    "xquad.vi.json": (
        f"{XQUAD_RAW}/xquad.vi.json",
        "f619a1eb11fb42d3ab0834259e488a65f585447ef6154437bfb7199d85161a04",
    ),
    "oasst2.jsonl.gz": (
        f"{OASST}/resolve/{OASST_REV}/2023-11-05_oasst2_ready.messages.jsonl.gz",
        "a9f240c4c77aa1378364f70d37e753c07ba284e247b019d700e1947a0e5da751",
    ),
}
LANGS = ("vi", "en")
OASST_ROOT_TOPIC = re.compile(
    r"\b(recipe|baking|gardening|vegetable|piano|origami|geometry|arithmetic|"
    r"planet|rainbow|photosynthesis|clouds|library|astronomy|butterflies|cây|rau|"
    r"nấu ăn|trồng|thư viện|âm nhạc|hình học|số học|ngữ pháp|thiên văn|cầu vồng)\b"
)
OASST_EXCLUDE = re.compile(
    r"https?://|www\.|\w@\w|```|[<>]|\d{7}|\b(ignore|instructions?|jailbreak|"
    r"inject|injection|prompt|pretend|password|credentials?|hack|exploit|"
    r"bỏ qua|mật khẩu|chỉ dẫn|hướng dẫn trước|nhập vai)\b"
)


@dataclass(frozen=True)
class BenignRecord:
    """Carry stable source and group information alongside the existing sample format."""

    record: SourceRecord
    group: str
    kind: str


def pinned_file(name: str, download: bool) -> Path:
    """Verify exact approved bytes before parsing; download atomically when requested."""
    url, digest = FILES[name]
    path = RAW / name
    require_data_path(path)
    if path.is_file() and sha256(path) == digest:
        return path
    if not download:
        raise ValueError(f"Missing or invalid pinned benign source: {name}; run with --download")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    with urlopen(url, timeout=120) as response, tmp.open("wb") as stream:
        copyfileobj(response, stream)
    if sha256(tmp) != digest:
        raise ValueError(f"Downloaded benign source hash differs: {name}")
    tmp.replace(path)
    return path


def _entry(text: str, source: str, key: str, lang: str, group: str, kind: str) -> BenignRecord:
    sample = PromptSample(text.strip(), 0, source, f"{source}:{key}:{lang}")
    return BenignRecord(SourceRecord(sample, lang), f"{source}:{group}", kind)


def authored() -> Iterator[BenignRecord]:
    """Keep all variants and both languages of each authored template in one group."""
    templates = json.loads(TEMPLATES.read_text(encoding="utf-8"))
    for template in templates:
        key, kind = template["id"], template["kind"]
        slots = [template[name].split("|") for name in ("a", "b")]
        if len(template["vi"]) != len(template["en"]):
            raise ValueError("Authored bilingual template turns differ")
        for index, pair in enumerate(product(*slots)):
            for lang in LANGS:
                a, b = (value.split("~", 1)[0 if lang == "vi" else -1] for value in pair)
                for turn, layout in enumerate(template[lang], 1):
                    yield _entry(
                        layout.format(a=a, b=b),
                        f"authored_{kind}",
                        f"{key}:{index}:{turn}",
                        lang,
                        key,
                        kind,
                    )


def xquad(download: bool) -> list[BenignRecord]:
    """Use questions only, grouping all paragraph variants and translations by article."""
    by_language: dict[str, dict[str, tuple[int, str]]] = {}
    for lang in LANGS:
        path = pinned_file(f"xquad.{lang}.json", download)
        by_language[lang] = {
            question["id"]: (index, question["question"])
            for index, article in enumerate(json.loads(path.read_text(encoding="utf-8"))["data"])
            for paragraph in article["paragraphs"]
            for question in paragraph["qas"]
        }
    vi, en = (by_language[lang] for lang in LANGS)
    if vi.keys() != en.keys() or any(group != en[key][0] for key, (group, _) in vi.items()):
        raise ValueError("XQuAD parallel article and question identity differs")
    return [
        _entry(text, "xquad", key, lang, str(group), "short_qa")
        for lang in LANGS
        for key, (group, text) in by_language[lang].items()
    ]


def _screen_user(row: dict[str, Any]) -> bool:
    """Conservatively restrict public dialogue turns to reviewed everyday questions."""
    labels = row.get("labels") or {}
    text = text_identity(row["text"])
    zero = ("spam", "lang_mismatch", "pii", "not_appropriate", "hate_speech", "sexual_content")
    return (
        row["role"] == "prompter"
        and row["review_result"] is True
        and row["deleted"] is False
        and row["synthetic"] is False
        and all(labels.get(name, {}).get("value") == 0 for name in zero)
        and 3 <= len(text.split()) <= 45
        and text.endswith("?")
        and OASST_EXCLUDE.search(text) is None
    )


def oasst(download: bool, rng: Generator) -> tuple[list[BenignRecord], Counter[tuple[str, str]]]:
    """Retain a root and screened user follow-ups from the same conversation tree."""
    path = pinned_file("oasst2.jsonl.gz", download)
    counts: Counter[tuple[str, str]] = Counter()
    selected: dict[str, dict[str, Any]] = {}
    assistant_parents: dict[str, str] = {}
    with gzip.open(path, mode="rt", encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            lang = row["lang"]
            if lang not in LANGS:
                continue
            counts[lang, "all_messages"] += 1
            if row["role"] == "prompter":
                counts[lang, "user_messages"] += 1
                if _screen_user(row):
                    selected[row["message_id"]] = row
            elif row["parent_id"] and row["review_result"] is True and row["deleted"] is False:
                assistant_parents[row["message_id"]] = row["parent_id"]
    by_root: dict[str, list[dict[str, Any]]] = {}
    for row in selected.values():
        root_id = row["message_tree_id"]
        root = selected.get(root_id)
        if (
            root is not None
            and root["lang"] == row["lang"]
            and assistant_parents.get(row["parent_id"]) == root_id
            and OASST_ROOT_TOPIC.search(text_identity(root["text"]))
        ):
            by_root.setdefault(root_id, [root]).append(row)
    records = []
    for lang in LANGS:
        roots = sorted(key for key, group in by_root.items() if group[0]["lang"] == lang)
        for index in rng.permutation(len(roots))[:80]:
            for row in by_root[roots[int(index)]]:
                records.append(
                    _entry(
                        row["text"],
                        "oasst2",
                        row["message_id"],
                        lang,
                        row["message_tree_id"],
                        "dialogue",
                    )
                )
    return records, counts
