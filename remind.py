# -*- coding: utf-8 -*-
"""할 일 알림 · 체크 안 된 할 일을 폰에 웹 푸시로 보냄 (GitHub Actions에서 3시간마다)

- 할 일 목록: 배포된 index.html의 체크 탭 (id · 제목 · 기본 완료 data-def · 시작 시각 data-from)
- 체크 상태: 폰들이 데이터 채널에 올린 v:3 메시지 (항목별 나중에 바꾼 쪽 우선)
- ntfy.sh는 메시지를 12시간만 보관 → 마지막 상태가 6시간 넘게 지났으면 합친 상태를 다시 올려 둠
- 폰 구독 정보: 사이트 체크 탭 「이 폰에서 알림 받기」 → v:4 메시지 (앱 설치 없음)
- 보낼 때 VAPID 비밀키는 GitHub 저장소 비밀값 VAPID_PRIVATE_KEY (공개키는 build.py에)
- 한국 시간 8~22시만 보내고, 새벽 회차는 상태 보관만
"""
import json, os, re, html, sys, time, urllib.request, datetime as dt
import webpush

SITE = 'https://hong-seok-young.github.io/sapporo-trip/'
DATA = 'sgtrip-LCIViULKlZ3R5QgRDkdHxrDJ'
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


def t36(x):
    try:
        return int(str(x), 36)
    except Exception:
        return -1


def check_state():
    """(체크 상태 v:3, 그 최신 시각, 푸시 구독 v:4, 그 최신 시각)"""
    raw = get('https://ntfy.sh/%s/json?poll=1&since=all' % DATA)
    cs, newest, subs, snewest = {}, 0, {}, 0
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
            if ev.get('event') != 'message':
                continue
            d = json.loads(ev.get('message', ''))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        if d.get('v') == 4:
            snewest = max(snewest, ev.get('time', 0))
            for k, v in (d.get('s') or {}).items():
                if isinstance(v, list) and len(v) >= 2 and isinstance(v[0], dict) and v[0].get('endpoint') and (k not in subs or t36(v[1]) >= t36(subs[k][1])):
                    subs[k] = v
            continue
        if d.get('v') != 3:
            continue
        newest = max(newest, ev.get('time', 0))
        for k, v in (d.get('c') or {}).items():
            if t36(v[1]) < 0:
                continue
            if k not in cs or t36(v[1]) > t36(cs[k][1]):
                cs[k] = [1 if v[0] else 0, v[1]]
    return cs, newest, subs, snewest


def main():
    now = dt.datetime.now(KST)
    items, (cs, newest, subs, snewest) = todo_items(), check_state()
    # 상태 · 구독 보관 연장 (12시간 지나면 ntfy에서 사라짐)
    if cs and time.time() - newest > 6 * 3600:
        post('https://ntfy.sh/' + DATA, json.dumps({'v': 3, 'c': cs}, separators=(',', ':')))
    if subs and time.time() - snewest > 6 * 3600:
        post('https://ntfy.sh/' + DATA, json.dumps({'v': 4, 's': subs}, separators=(',', ':')))
    print(now.isoformat(), 'subs', len(subs), [v[2] if len(v) > 2 else '?' for v in subs.values()])
    if not (8 <= now.hour < 22) and '--now' not in sys.argv:
        print('밤 · 보관만'); return
    if now > STOP_AFTER:
        print('여행 중 · 알림 종료'); return
    left = []
    for it in items:
        e = cs.get(it['id'])
        done = bool(e[0]) if e else it['def']
        if done or (it['from'] and now < it['from']):
            continue
        left.append(it['title'])
    print('items', len(items), 'left', left)
    if not left or '--dry' in sys.argv:
        return
    key = os.environ.get('VAPID_PRIVATE_KEY', '').strip()
    if not key:
        print('VAPID_PRIVATE_KEY 없음 · 보내지 않음'); return
    dday = (dt.date(2026, 12, 3) - now.date()).days
    payload = {'title': '할 일 %d개 남음%s' % (len(left), (' · 출발 D-%d' % dday) if dday > 0 else ''),
               'body': '\n'.join('· ' + t for t in left[:6]) + ('\n· 외 %d개' % (len(left) - 6) if len(left) > 6 else '') + '\n누르면 체크 탭 · 체크하면 알림 멈춤',
               'url': SITE + '#check', 'tag': 'todo'}
    codes = {k: webpush.send(v[0], payload, key) for k, v in subs.items()}
    print('push', codes)
    # 결과 기록 (사이트는 v:5 무시) · 확인용
    post('https://ntfy.sh/' + DATA, json.dumps({'v': 5, 'at': now.isoformat(timespec='minutes'), 'left': len(left), 'push': codes}, separators=(',', ':')))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:   # ntfy 한도 · 일시 오류 → 다음 회차에 다시 (실패 메일 안 가게 0으로 끝냄)
        print('skip:', repr(e))
