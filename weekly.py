"""Build the Tuesday cumulative catalog. Run from the catalog repository root."""
import datetime
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))

def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()

def norm(value):
    return re.sub(r"[^\w가-힣]", "", value).casefold()

def fetch(url):
    try:
        with urlopen(url, timeout=25) as response:
            return json.load(response)
    except Exception as error:
        raise RuntimeError("작품 제공처 조회 실패: " + type(error).__name__) from None

def kmas(**params):
    params.update(prvKey=os.environ["KMAS_KEY"], pageNo=1, viewItemCnt=100)
    data = fetch("https://www.kmas.or.kr/openapi/search/bookAndWebtoonList?" + urlencode(params))
    result = data["result"]
    if result["resultState"] != "success":
        if "데이터가 없습니다" in result["resultMessage"]:
            return []
        raise RuntimeError("규장각 API 승인 또는 응답 확인 필요")
    return data["itemList"]

def collect():
    week = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%G-W%V")
    manifest = read("manifest.json")
    root = read("catalog-v%d.json" % manifest["catalogVersion"])
    if root.get("kmasWeek") == week:
        print("이번 주 배포 완료")
        return
    rows = root["webtoons"]
    seen = {(cat,norm(t)) for cat,t in read("bundled-comics.json")}
    seen.update((r.get("category","웹툰"),norm(r["title"])) for r in rows)
    added = []
    def add(item, category, direct="", reason="규장각 조회"):
        title = (item.get("prdctNm") or "").strip()
        identity = (category,norm(title))
        author = item.get("pictrWritrNm") or item.get("sntncWritrNm") or ""
        if not title or len(title)>100 or identity in seen or not author or not re.search("[가-힣]",title):
            return False
        if category=="만화" and (not item.get("isbn") or item.get("pltfomCdNm")):
            return False
        key = hashlib.sha256(("|".join(identity)).encode()).hexdigest()[:24]
        genre = item.get("mainGenreCdNm") or ""
        tags = [g for g in re.split(r"[^가-힣a-zA-Z0-9_]+",genre) if 0<len(g)<=24][:8]
        added.append(dict(id="kmas_"+key,title=title,category=category,platform="네이버웹툰" if direct else item.get("pltfomCdNm") or "미지정",
            progressUnit="화" if category=="웹툰" else "권",days=[],status="모름",url=direct,
            tags=tags,description=f"{category} · {genre}\n작가 {author}"[:500],
            metadataNote="출처 한국만화영상진흥원 만화규장각 · "+reason,
            checkedAt=datetime.date.today().isoformat()))
        seen.add(identity)
        return True

    days = fetch("https://comic.naver.com/api/webtoon/titlelist/weekday?order=view")["titleListMap"]
    ranks = sorted((rank,day,w["titleId"],w) for day,works in days.items() for rank,w in enumerate(works))
    attempted = set()
    for rank,day,number,w in ranks:
        name = w["titleName"]
        if len(added)>=30 or len(attempted)>=140: break
        if number in attempted or w.get("adult") or ("웹툰",norm(name)) in seen: continue
        attempted.add(number)
        authors = {norm(a) for a in re.split(r"[/,]",w["author"]) if a.strip()}
        for item in kmas(title=name):
            credits = {norm(a) for field in ("pictrWritrNm","sntncWritrNm") for a in re.split(r"[/,]",item.get(field) or "") if a.strip()}
            if norm(item.get("prdctNm") or "")==norm(name) and authors & credits and "네이버" in (item.get("pltfomCdNm") or ""):
                add(item,"웹툰","https://comic.naver.com/webtoon/list?titleId="+str(number),f"네이버웹툰 요일별 인기순 {rank+1}위")
                break
    for publisher in ("대원씨아이","학산문화사","서울미디어코믹스","소미미디어","영상출판미디어"):
        for item in kmas(plscmpnIdNm=publisher):
            if len(added)>=50: break
            add(item,"만화",reason="출판사별 규장각 등록 목록")
        if len(added)>=50: break
    if len(added)<50:
        for item in kmas(pltfomCdNm="네이버웹툰"):
            if len(added)>=50: break
            add(item,"웹툰")
    print("선정",len(added),"작품",json.dumps([x["title"] for x in added],ensure_ascii=False))
    if not added or "--publish" not in sys.argv: return
    root["catalogVersion"] += 1
    root["kmasWeek"] = week
    rows.extend(added)
    assert len({r["id"] for r in rows})==len(rows)
    payload = encode(root)
    assert len(payload)<12*1024*1024 and len(rows)<=20000
    name = "catalog-v%d.json" % root["catalogVersion"]
    assert not Path(name).exists()
    Path(name).write_bytes(payload)
    manifest.update(catalogVersion=root["catalogVersion"],catalogUrl=manifest["catalogUrl"].rsplit("/",1)[0]+"/"+name,sha256=hashlib.sha256(payload).hexdigest())
    Path("manifest.json").write_bytes(encode(manifest))

if __name__=="__main__":
    collect()
