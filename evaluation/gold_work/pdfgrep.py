import sys, re, pymupdf
path, pat = sys.argv[1], sys.argv[2]
ctx = int(sys.argv[3]) if len(sys.argv) > 3 else 150
doc = pymupdf.open(path)
rx = re.compile(pat)
n = 0
for i, page in enumerate(doc, 1):
    t = page.get_text()
    for m in rx.finditer(t):
        s = t[max(0, m.start() - ctx): m.end() + ctx].replace("\n", " | ")
        print(f"p{i}: ...{s}...")
        n += 1
        if n > 25:
            sys.exit()
