# -*- coding: utf-8 -*-
"""할 일 알림 · 체크 안 된 할 일을 ntfy 알림 채널로 보냄 (GitHub Actions에서 3시간마다)

- 할 일 목록: 배포된 index.html의 체크 탭 (id · 제목 · 기본 완료 data-def · 시작 시각 data-from)
- 체크 상태: 폰들이 데이터 채널에 올린 v:3 메시지 (항목별 나중에 바꾼 쪽 우선)
- ntfy.sh는 메시지를 12시간만 보관 → 마지막 상태가 6시간 넘게 지났으면 합친 상태를 다시 올려 둠
- 폰에서는 ntfy 앱으로 알림 채널(ALERT)만 구독
"""
import json, re, html, sys, time, urllib.request, datetime as dt

SITE = 'https://hong-seok-young.github.io/sapporo-trip/'
DATA = 'sgtrip-LCIViULKlZ3R5QgRDkdHxrDJ'
ALERT = DATA + '-alert'
KST = dt.timezone(dt.timedelta(hours=9))
STOP_AFTER = dt.datetime(2026, 12, 4, 12, 0, tzinfo=KST)   # 여행 중반 이후엔 할 일 알림 끝
UA = {'User-Agent': 'sapporo-trip-reminder'}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode('utf-8')


def post(url, body, headers=None):
    req = urllib.request.Request(url, data=body.encode('utf-8'), headers={**UA, **(headers or {})}, method='POST')
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def todo_items():
    page = get(SITE + 'index.html?nc=%d' % time.time())
    out = []
    for ul in re.findall(r'<ul class="checks" data-l="todo">(.*?)</ul>', page, flags=re.S):
        for m in re.finditer(r'<input type="checkbox" ([^>]*)><span>(.*?)(?:<span class="x">|</span>)', ul, flags=re.S):
            attrs, body = m.group(1), m.group(2)
            iid = re.search(r'id="([^"]+)"', attrs).group(1)
            frm = re.search(r'data-from="([^"]+)"', attrs)
            out.append({'id': iid, 'title': html.unescape(re.sub(r'<[^>]+>', '', body)).strip(),
                        'def': 'data-def="1"' in attrs,
                        'from': dt.datetime.fromisoformat(frm.group(1)) if frm else None})
    return out


def check_state():
    raw = get('https://ntfy.sh/%s/json?poll=1&since=all' % DATA)
    cs, newest = {}, 0
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
            if ev.get('event') != 'message':
                continue
            d = json.loads(ev.get('message', ''))
        except Exception:
            continue
        if not isinstance(d, dict) or d.get('v') != 3:
            continue
        newest = max(newest, ev.get('time', 0))
        for k, v in (d.get('c') or {}).items():
            try:
                t = int(str(v[1]), 36)
            except Exception:
                continue
            if k not in cs or t > int(str(cs[k][1]), 36):
                cs[k] = [1 if v[0] else 0, v[1]]
    return cs, newest


def main():
    now = dt.datetime.now(KST)
    items, (cs, newest) = todo_items(), check_state()
    # 상태 보관 연장 (12시간 지나면 ntfy에서 사라짐)
    if cs and time.time() - newest > 6 * 3600:
        post('https://ntfy.sh/' + DATA, json.dumps({'v': 3, 'c': cs}, separators=(',', ':')))
    if now > STOP_AFTER:
        print('여행 중 · 알림 종료'); return
    left = []
    for it in items:
        e = cs.get(it['id'])
        done = bool(e[0]) if e else it['def']
        if done or (it['from'] and now < it['from']):
            continue
        left.append(it['title'])
    print(now.isoformat(), 'items', len(items), 'left', left)
    if not left or '--dry' in sys.argv:
        return
    msg = '\n'.join('· ' + t for t in left[:8]) + ('\n· 외 %d개' % (len(left) - 8) if len(left) > 8 else '')
    body = {'topic': ALERT, 'title': '할 일 %d개 남음 · 삿포로 D-%d' % (len(left), (dt.date(2026, 12, 3) - now.date()).days),
            'message': msg + '\n\n사이트 체크 탭에서 체크하면 알림이 멈춰요', 'click': SITE, 'tags': ['ballot_box_with_check'], 'priority': 4}
    print('sent', post('https://ntfy.sh/', json.dumps(body, ensure_ascii=False), {'Content-Type': 'application/json'}))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:   # ntfy 한도 · 일시 오류 → 다음 회차에 다시 (실패 메일 안 가게 0으로 끝냄)
        print('skip:', repr(e))
