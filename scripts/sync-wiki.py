#!/usr/bin/env python3
# docs/ 폴더의 마크다운을 GitHub 위키 페이지로 렌더링한다. 저장소를 소스 오브
# 트루스로 삼아 위키는 자동 생성물이며, 이 스크립트가 모든 위키 페이지를 만든다.
# 동작: (1) docs/**/*.md 를 전부 발견해 각 문서에 안정적인 위키 슬러그를 부여하고,
# (2) 문서 사이 상대 링크(파일명 기준)는 위키 페이지로, 저장소 상대 링크(../ 또는
# ./)는 github.com 의 blob/tree URL(+앵커)로 바꾸고, (3) Home·_Sidebar·_Footer 와
# Security-Evolution 색인 페이지를 생성한다. 큐레이션 맵에 없는 새 문서도 자동으로
# 슬러그를 받아 색인에 들어가므로 누락되지 않는다. 표준 라이브러리만 쓰고
# 네트워크에 접속하지 않아 결정론적이다(-I 로 실행). git clone/commit/push 는
# .github/workflows/wiki.yml 이 맡고, 이 스크립트는 --out 디렉터리에 파일만 쓴다.
#
# 사용법: python3 -I scripts/sync-wiki.py --docs docs --out <wiki-clone-dir>
import argparse
import pathlib
import re
import sys

REPO = "https://github.com/AdamWaldie/AdamsARTEX"

# 큐레이션된 상단 문서: basename -> (slug, 표시 제목, 섹션)
CURATED = {
    "WHATS-ADDED.md": ("What-AdamsARTEX-Adds", "What AdamsARTEX Adds", "Getting started"),
    "INSTALL.md": ("Installation", "Installation", "Getting started"),
    "BEST_PRACTICES.md": ("Best-Practices", "Best Practices", "Getting started"),
    "ARCHITECTURE.md": ("Architecture", "Architecture", "Architecture & the fork"),
    "FORK.md": ("The-Fork", "The Fork", "Architecture & the fork"),
    "FORK-MAINTENANCE.md": ("Fork-Maintenance", "Fork Maintenance", "Architecture & the fork"),
    "SKILLS.md": ("Skills", "Skills", "The arsenal"),
    "CUSTOM_TOOLS.md": ("Custom-Tools", "Custom Tools", "The arsenal"),
    "MCP.md": ("MCP-Integrations", "MCP Integrations", "The arsenal"),
    "STEALTH.md": ("Stealth-and-Fingerprint-Control", "Stealth & Fingerprint Control", "Operational security"),
    "OPSEC-DECOYS.md": ("OPSEC-and-Decoy-Detection", "OPSEC & Decoy Detection", "Operational security"),
    "REDIRECTOR.md": ("Redirector", "Redirector", "Operational security"),
    "defense-en.md": ("Defense-and-Detection", "Defense & Detection (EN)", "Defense"),
    "defense-ko.md": ("Defense-and-Detection-Korean", "Defense & Detection (한국어)", "Defense"),
    "finding-traffic-evidence-en.md": ("Finding-Traffic-Evidence", "Finding Traffic Evidence (EN)", "Defense"),
    "finding-traffic-evidence-ko.md": ("Finding-Traffic-Evidence-Korean", "Finding Traffic Evidence (한국어)", "Defense"),
    "finding-traffic-evidence-zh.md": ("Finding-Traffic-Evidence-Chinese", "Finding Traffic Evidence (中文)", "Defense"),
    "ULTRA_INTEGRATION.md": ("Ultra-Integration-Audit", "Ultra Integration Audit", "Reference"),
}

SECTION_ORDER = [
    "Getting started",
    "Architecture & the fork",
    "The arsenal",
    "Operational security",
    "Defense",
    "Security Evolution",
    "Reference",
    "More",
]

ACRONYMS = {"api": "API", "rbac": "RBAC", "mcp": "MCP", "c2": "C2", "opsec": "OPSEC"}
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
LINK_RE = re.compile(r"\]\(([^)]+)\)")


def titleize(stem: str) -> str:
    out = []
    for tok in stem.split("-"):
        if tok.isdigit():
            out.append(tok)
        elif tok.lower() in ACRONYMS:
            out.append(ACRONYMS[tok.lower()])
        else:
            out.append(tok.capitalize())
    return "-".join(out)


def discover(docs: pathlib.Path):
    """Return ordered list of page dicts and a basename->slug link map."""
    pages = []
    curated_order = list(CURATED.keys())  # 섹션 안에서 선언 순서를 유지하기 위한 기준.
    auto_seq = 0
    for p in sorted(docs.rglob("*.md")):
        rel = p.relative_to(docs)
        base = p.name
        parts = rel.parts
        if base in CURATED:
            slug, title, section = CURATED[base]
        elif parts and parts[0] == "security-evolution":
            stem = p.stem
            slug = "Security-Evolution-" + titleize(stem)
            title = titleize(stem).replace("-", " ")
            section = "Security Evolution"
        else:
            slug = titleize(p.stem)
            title = titleize(p.stem).replace("-", " ")
            section = "More"
        if base in CURATED:
            order = curated_order.index(base)
        else:
            order = 1000 + auto_seq  # 큐레이션 뒤에, 경로 정렬 순서를 유지.
            auto_seq += 1
        pages.append({"path": p, "rel": rel, "base": base, "slug": slug,
                      "title": title, "section": section, "order": order})
    linkmap = {pg["base"]: pg["slug"] for pg in pages}
    # 슬러그 충돌 방어 (basename 은 저장소에서 유일하지만 안전망).
    seen = {}
    for pg in pages:
        if pg["slug"] in seen and seen[pg["slug"]] != pg["base"]:
            raise SystemExit("slug collision: %s" % pg["slug"])
        seen[pg["slug"]] = pg["base"]
    return pages, linkmap


def fix_target(target: str, linkmap) -> str:
    raw = target.strip()
    anchor = ""
    if "#" in raw and not raw.startswith("#"):
        raw, a = raw.split("#", 1)
        anchor = "#" + a
    if raw == "" or raw.startswith(("http://", "https://", "mailto:")):
        return target
    base = raw.rstrip("/").split("/")[-1]
    # 다른 문서로의 링크는 파일명 기준으로 위키 슬러그에 매핑한다.
    if base in linkmap:
        return linkmap[base] + anchor
    # 저장소 상대 경로 -> github.com URL.
    if raw.startswith("../"):
        relpath = raw[3:]
    elif raw.startswith("./"):
        relpath = "docs/" + raw[2:]
    else:
        return target  # 알 수 없는 상대 경로는 그대로 둔다.
    kind = "tree" if raw.endswith("/") else "blob"
    if raw.lower().endswith(IMG_EXT):
        return "%s/blob/main/%s?raw=true%s" % (REPO, relpath, anchor)
    return "%s/%s/main/%s%s" % (REPO, kind, relpath.rstrip("/"), anchor)


def transform(text: str, linkmap) -> str:
    return LINK_RE.sub(lambda m: "](" + fix_target(m.group(1), linkmap) + ")", text)


def page_wrapper(body: str, rel: pathlib.PosixPath) -> str:
    head = "[🏠 Home](Home) · [📦 Repository](%s)\n\n---\n\n" % REPO
    src = str(rel).replace("\\", "/")
    foot = ("\n\n---\n\n<sub>Auto-generated from [`docs/%s`](%s/blob/main/docs/%s) "
            "by `scripts/sync-wiki.py`. Edit the source doc, not this page — "
            "wiki edits are overwritten on the next sync. AGPL-3.0 · for "
            "authorized, in-scope security testing only.</sub>\n" % (src, REPO, src))
    return head + body.rstrip() + foot


HOME_INTRO = """# 🛡️ AdamsARTEX Wiki

**AdamsARTEX** is a fork of **[ARTEX Ultra](https://github.com/markmini1234/ARTEX-Ultra)** — a self-defending security-agent platform (Go backend + Next.js frontend) that runs LLM multi-agent penetration tests behind a policy gate which explains and audits every tool call — with the **AdamsARTEX offensive arsenal folded in natively**. A fresh boot already ships the skills, custom tools, intercept rules and (disabled) MCP presets, correctly gated.

> 📦 Repository: **[AdamWaldie/AdamsARTEX](%(repo)s)** · Licence: **AGPL-3.0-or-later**

---

## 🚨 Read this first — authorized use only

This repository is published **for use only within authorized environments, and only to build defensive and detection capabilities.** ARTEX is an autonomous offensive tool powerful enough to carry an attack from reconnaissance through intrusion to exfiltration with little human involvement, so the harm from misuse is large. It is **not** published to help attackers — its purpose is to help defenders understand how autonomous AI attacks work and build the capability to detect and block them.

- **Unauthorized use is a crime in itself.** Do not scan, probe or exploit systems you do not own or lack explicit written authorization for.
- **Do not target live services or other parties' assets.** Verify only against deliberately vulnerable targets you own (e.g. OWASP Juice Shop, DVWA) in isolated labs.
- **Read it from a defender's point of view** — see the **[Defense & Detection](Defense-and-Detection)** material.

---
""" % {"repo": REPO}


def build_home(pages) -> str:
    out = [HOME_INTRO, "## 📚 Pages\n"]
    by_section = {}
    for pg in pages:
        by_section.setdefault(pg["section"], []).append(pg)
    for section in SECTION_ORDER:
        items = by_section.get(section)
        if not items:
            continue
        items.sort(key=lambda x: x["order"])
        out.append("### %s\n" % section)
        for pg in items:
            out.append("- **[%s](%s)**" % (pg["title"], pg["slug"]))
        out.append("")
    out.append("---\n")
    out.append("<sub>This wiki is generated from the repository's "
               "[`docs/`](%s/tree/main/docs) folder by `scripts/sync-wiki.py`. "
               "When a page and the underlying doc disagree, the repository is "
               "the source of truth.</sub>" % REPO)
    return "\n".join(out) + "\n"


def build_sidebar(pages) -> str:
    out = ["### 🛡️ AdamsARTEX\n", "**[🏠 Home](Home)**", "[📦 Repository](%s)\n" % REPO]
    by_section = {}
    for pg in pages:
        by_section.setdefault(pg["section"], []).append(pg)
    for section in SECTION_ORDER:
        items = by_section.get(section)
        if not items:
            continue
        items.sort(key=lambda x: x["order"])
        out.append("**%s**" % section)
        for pg in items:
            out.append("- [%s](%s)" % (pg["title"], pg["slug"]))
        out.append("")
    out.append("---")
    out.append("<sub>AGPL-3.0 · authorized testing only</sub>")
    return "\n".join(out) + "\n"


FOOTER = ("<sub>**[AdamsARTEX](%(repo)s)** — a fork of "
          "[ARTEX Ultra](https://github.com/markmini1234/ARTEX-Ultra). "
          "AGPL-3.0-or-later. **For authorized, in-scope security testing only.** "
          "This wiki is generated from the repository's `docs/`; the repository "
          "is the source of truth.</sub>\n") % {"repo": REPO}


def build_secevo_index(pages) -> str:
    items = sorted([pg for pg in pages if pg["section"] == "Security Evolution"], key=lambda x: x["order"])
    if not items:
        return ""
    out = ["[🏠 Home](Home) · [📦 Repository](%s)\n\n---\n" % REPO,
           "# Security Evolution\n",
           "The design track for turning ARTEX into a self-defending platform — "
           "current-state audit, architecture decision records, data model, API "
           "spec, and the phased build-out. Source: "
           "[`docs/security-evolution/`](%s/tree/main/docs/security-evolution).\n" % REPO]
    for pg in items:
        out.append("- **[%s](%s)**" % (pg["title"], pg["slug"]))
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", default="docs")
    ap.add_argument("--out", required=True, help="wiki clone directory to write into")
    args = ap.parse_args()

    docs = pathlib.Path(args.docs)
    out = pathlib.Path(args.out)
    if not docs.is_dir():
        sys.exit("docs dir not found: %s" % docs)
    out.mkdir(parents=True, exist_ok=True)

    pages, linkmap = discover(docs)

    # 생성물(Home/_Sidebar/_Footer/Security-Evolution)이 실제 문서 슬러그와
    # 충돌하지 않도록 예약어로 둔다.
    reserved = {"Home", "_Sidebar", "_Footer", "Security-Evolution"}
    for pg in pages:
        if pg["slug"] in reserved:
            sys.exit("doc slug collides with a generated page: %s" % pg["slug"])

    # 이전 동기화가 남긴 .md 페이지를 지운다(문서 삭제가 위키에 반영되도록).
    # .git 과 소문자 git 특수 파일은 건드리지 않는다.
    for f in out.glob("*.md"):
        f.unlink()

    written = []
    for pg in pages:
        body = pg["path"].read_text(encoding="utf-8")
        (out / (pg["slug"] + ".md")).write_text(
            page_wrapper(transform(body, linkmap), pg["rel"]), encoding="utf-8")
        written.append(pg["slug"])

    (out / "Home.md").write_text(build_home(pages), encoding="utf-8")
    (out / "_Sidebar.md").write_text(build_sidebar(pages), encoding="utf-8")
    (out / "_Footer.md").write_text(FOOTER, encoding="utf-8")
    secevo = build_secevo_index(pages)
    if secevo:
        (out / "Security-Evolution.md").write_text(secevo, encoding="utf-8")

    print("synced %d doc pages + Home/_Sidebar/_Footer%s" % (
        len(written), "/Security-Evolution" if secevo else ""))


if __name__ == "__main__":
    main()
