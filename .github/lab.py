import time, urllib.request, urllib.parse, re, json
from concurrent.futures import ThreadPoolExecutor
from ddgs import DDGS
from ddgs.engines import ENGINES
Q = ["newest version of Python", "who won the last Formula 1 race", "best laptop for video editing 2026"]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"}
def get(u, h=UA): return urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=10).read().decode("utf-8", "replace")
def rss(u, h=UA): return [re.sub("<[^>]+>|CDATA|[\\[\\]!]", "", t)[:60] for t in re.findall(r"<item>.*?<title>(.*?)</title>", get(u, h), re.S)]
q = urllib.parse.quote_plus
tests = {f"{k}/{b}": (lambda x, k=k, b=b: [r["title"][:60] for r in getattr(DDGS(timeout=8), k)(x, max_results=8, backend=b)]) for k in ("text", "news") for b in ENGINES[k]}
tests["text/auto"] = lambda x: [r["title"][:60] for r in DDGS(timeout=8).text(x, max_results=8)]
tests["news/auto"] = lambda x: [r["title"][:60] for r in DDGS(timeout=8).news(x, max_results=8)]
tests["bing rss"] = lambda x: rss("https://www.bing.com/search?format=rss&q=" + q(x))
tests["bing rss plain agent"] = lambda x: rss("https://www.bing.com/search?format=rss&q=" + q(x), {"User-Agent": "Mozilla/5.0 (compatible; PersonalAssistant/1.0)"})
tests["bing news rss"] = lambda x: rss("https://www.bing.com/news/search?format=rss&q=" + q(x))
tests["google news rss"] = lambda x: rss("https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q=" + q(x))
tests["wikipedia"] = lambda x: [r["title"] for r in json.loads(get("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srsearch=" + q(x), {"User-Agent": "PersonalAssistant/1.0"}))["query"]["search"]]
def run(name):
    out = []
    for x in Q:
        t = time.time()
        try: r = tests[name](x); out.append(f"{len(r)} in {time.time()-t:.1f}s {r[:2]}")
        except Exception as e: out.append(f"{type(e).__name__} {str(e)[:70]} {time.time()-t:.1f}s")
    return name, out
with ThreadPoolExecutor(5) as p:
    for name, out in p.map(run, tests):
        print(name); [print("    ", o, flush=True) for o in out]
