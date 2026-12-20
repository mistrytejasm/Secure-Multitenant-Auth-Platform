"""Language detection must be deterministic and thread-safe.

Regression: without a lock, langdetect returned wrong results under the
Celery threads pool (Chinese -> no language, English -> "af").
"""

from concurrent.futures import ThreadPoolExecutor

from app.ingestion.extraction.language import detect_language, language_distribution

ZH = ["所有员工的密码长度必须至少为十四个字符，并且每九十天更换一次。", "公司笔记本电脑必须启用全盘加密。"]
EN = [
    "The company provides a laptop and a 300 EUR home-office stipend once per year.",
    "Core collaboration hours are 10:00 to 15:00 in the local time zone.",
]
HI = ["प्रत्येक कर्मचारी को हर वर्ष 12 दिन की बीमारी की छुट्टी मिलती है।"]


def test_detects_languages():
    assert detect_language(EN[0]) == "en"
    assert detect_language(ZH[0]) == "zh-cn"
    assert detect_language(HI[0]) == "hi"
    assert detect_language("short") is None


def test_mixed_document_distribution():
    dist = language_distribution(EN + HI)
    assert set(dist) == {"en", "hi"} and abs(sum(dist.values()) - 1) < 0.01


def test_thread_safe_under_concurrency():
    def run(i):
        return language_distribution(ZH if i % 2 else EN)

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(run, range(200)))
    assert all(r == ({"zh-cn": 1.0} if i % 2 else {"en": 1.0}) for i, r in enumerate(results))
