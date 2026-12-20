"""Render a docs/*.md file as a self-contained HTML page.

    python docs/tools/md_to_artifact.py docs/FAILURE_HANDLING_AND_CONSISTENCY.md out/failure.html

Markdown stays the source of truth (it lives in the repo and is reviewed
with the code); the HTML is generated from it. ASCII diagrams in fenced code
blocks are kept verbatim in horizontally scrollable <pre> blocks, tables
become responsive, and a row of section links is added for long documents.
"""

import html
import re
import sys
from pathlib import Path

import markdown

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#0e0e0e);--ink:light-dark(#111,#ececec);--mute:light-dark(#555,#a3a3a3);
--line:light-dark(#d9d9d9,#2c2c2c);--red:#e4002b;--code:light-dark(#f4f4f4,#171717)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16.5px/1.6 Archivo,system-ui,sans-serif;overflow-x:clip}
header{border-top:10px solid var(--ink);padding:40px 20px 24px;max-width:1080px;margin:auto}
header h1{font-family:Archivo,sans-serif;font-stretch:112%;font-weight:800;font-size:clamp(32px,5vw,50px);line-height:1.05;margin:0 0 14px}
header p{color:var(--mute);max-width:70ch;margin:0}
nav{position:sticky;top:0;background:var(--bg);border-block:1px solid var(--line);z-index:2}
nav div{display:flex;gap:18px;max-width:1080px;margin:auto;padding:10px 20px;overflow-x:auto;white-space:nowrap}
nav a{flex:none;color:var(--ink);text-decoration:none;font-size:14px}nav a:hover{color:var(--red)}
main{max-width:1080px;margin:auto;padding:8px 20px 80px}
main>*{max-width:76ch}main>pre,main>.scroll,main>table{max-width:none}
h2{font-stretch:112%;font-weight:800;font-size:28px;line-height:1.15;border-top:3px solid var(--ink);padding-top:14px;margin:56px 0 14px}
h3{font-size:19px;margin:32px 0 8px}
h2::before{content:"";display:inline-block;width:14px;height:14px;background:var(--red);margin-right:10px;vertical-align:2px}
a{color:var(--red)}
code{font:14px/1.5 ui-monospace,Consolas,monospace;background:var(--code);padding:1px 5px;border-radius:3px;overflow-wrap:anywhere}
pre{background:var(--code);border-left:4px solid var(--ink);padding:14px 16px;overflow-x:auto;position:relative}
pre code{background:none;padding:0;overflow-wrap:normal;white-space:pre;font-size:13px}
pre button{position:absolute;top:6px;right:6px;font:13px Archivo,sans-serif;padding:6px 10px;min-height:32px;background:var(--bg);color:var(--ink);border:1px solid var(--line);cursor:pointer}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:15px;margin:12px 0}
th{text-align:left;border-bottom:2px solid var(--ink);padding:8px 10px;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:8px 10px;vertical-align:top}
blockquote{margin:0;padding:4px 0 4px 18px;border-left:4px solid var(--red);color:var(--mute)}
@media(max-width:600px){table{font-size:13px}.stack thead{display:none}.stack tr{display:grid;padding-block:10px}
.stack td{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}
.stack td::before{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;font-weight:600;white-space:normal}.stack td:empty{display:none}}
"""

SCRIPT = """<script>{
for(const c of document.querySelectorAll('.stack td:not([data-l])')){let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}
for(const p of document.querySelectorAll('pre')){const b=document.createElement('button');b.textContent='Copy';
b.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(p.querySelector('code').innerText);b.textContent='Copied'}catch{b.textContent='Select and copy'}setTimeout(()=>b.textContent='Copy',1500)});p.append(b)}
}</script>"""


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "section"


def build(md_text: str) -> tuple[str, str, str, str, list[tuple[str, str]]]:
    title_match = re.search(r"^# (.+)$", md_text, re.M)
    title = title_match.group(1).strip() if title_match else "Document"
    body_md = md_text[title_match.end():] if title_match else md_text
    lead = ""
    m = re.match(r"\s*((?:> .*\n?)+)", body_md)
    if m:
        lead = " ".join(line[2:].strip() for line in m.group(1).splitlines())
        body_md = body_md[m.end():]
    body = markdown.markdown(body_md, extensions=["fenced_code", "tables", "sane_lists"])
    sections = []

    def add_id(match):
        text = re.sub(r"<[^>]+>", "", match.group(1))
        sid = slug(text)
        sections.append((sid, html.unescape(text)))
        return f'<h2 id="{sid}">{match.group(1)}</h2>'

    body = re.sub(r"<h2>(.*?)</h2>", add_id, body)
    body = body.replace("<table>", '<div class="scroll"><table class="stack">').replace("</table>", "</table></div>")
    body = re.sub(r"<hr\s*/?>", "", body)
    lead_html = markdown.markdown(lead)[3:-4] if lead else ""
    return title, lead, lead_html, body, sections


def render(md_path: Path) -> str:
    title, lead, lead_html, body, sections = build(md_path.read_text(encoding="utf-8"))
    plain_lead = re.sub(r"[`*_\[\]()]", "", lead)
    search = (f"A technical reference page: {plain_lead[:300]} "
              "Long-form engineering documentation with ASCII diagrams, tables and code, in a Swiss-timetable style.")[:590]
    nav = "".join(f'<a href="#{sid}">{html.escape(re.sub(r"^\\d+\\.\\s*", "", text))}</a>' for sid, text in sections)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(search, quote=True)}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,400..800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body>
<header><h1>{html.escape(title)}</h1><p>{lead_html}</p></header>
{f'<nav><div class="scroll">{nav}</div></nav>' if len(sections) > 3 else ''}
<main>{body}</main>
{SCRIPT}
</body></html>"""


if __name__ == "__main__":
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(render(src), encoding="utf-8")
    print(f"wrote {dst} ({dst.stat().st_size // 1024} KB)")
