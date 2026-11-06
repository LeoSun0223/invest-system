import json, sys, glob, os

p = glob.glob('/Users/leo/.workbuddy/projects/Users-leo-AI-Invest/*/tool-results/mcp-westock-mcp-data_fund_flow-*.txt')
p.sort(key=os.path.getmtime)
path = p[-1]
d = json.load(open(path))['data']

out = []
for code, blk in d.items():
    rows = sorted(blk['data'], key=lambda r: r['date'])
    n = len(rows)

    def s(k):
        return sum(float(r['MainNetFlow']) for r in k) / 1e8

    main_amt = sum(float(r['MainInFlow']) + float(r['MainOutFlow']) for r in rows[-20:]) / 2 / 1e8
    out.append((code, n, rows[0]['date'], rows[-1]['date'], s(rows[-5:]), s(rows[-20:]), main_amt))

print("code rows span d5(亿) d20(亿) main_amt_avg20(亿)")
for r in out:
    print("%s %d %s..%s %+.3f %+.3f %.2f" % r)
