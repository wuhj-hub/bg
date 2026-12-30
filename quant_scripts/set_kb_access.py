#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置知识库文件的可查看权限（成员不可见）

用法：
  python3 set_kb_access.py --kb ima_kb_b5qpEC7v --kb-name 报告 --name "猛兽体系报告_2026-12-08.md" --status 1

access_status: 1=不可查看不可导出  2=可查看不可导出  3=可查看可导出
"""
import argparse
import json
import os
import sys
import time
import urllib.request


def api(path, body):
    cid = os.environ.get("IMA_OPENAPI_CLIENTID", "")
    key = os.environ.get("IMA_OPENAPI_APIKEY", "")
    if not cid or not key:
        raise SystemExit("缺少 IMA_OPENAPI_CLIENTID / IMA_OPENAPI_APIKEY")
    req = urllib.request.Request(
        "https://ima.qq.com/" + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"ima-openapi-clientid": cid, "ima-openapi-apikey": key,
                 "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def find_media_list(kb, name, folder=""):
    body = {"knowledge_base_id": kb, "limit": 50, "page": 1}
    if folder:
        body["folder_id"] = folder
    r = api("openapi/wiki/v1/get_knowledge_list", body)
    data = r.get("data") or {}
    items = data.get("knowledge_list") or data.get("info_list") or []
    for it in items:
        if (it.get("title") or it.get("name")) == name:
            return it.get("media_id") or it.get("id")
    return None


def find_media(kb, name):
    r = api("openapi/wiki/v1/search_knowledge",
            {"knowledge_base_id": kb, "query": name, "limit": 20})
    data = r.get("data") or {}
    items = data.get("info_list") or data.get("knowledge_list") or []
    for it in items:
        if it.get("title") == name or it.get("name") == name:
            return it.get("media_id") or it.get("id")
    return None


def find_media_retry(kb, name, folder="", tries=4, wait=5):
    """上传后索引有延迟，多次重试查找（2026-12-09）。"""
    for i in range(tries):
        mid = find_media(kb, name) or find_media_list(kb, name, folder)
        if mid:
            return mid
        if i < tries - 1:
            time.sleep(wait)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", required=True)
    ap.add_argument("--kb-name", default="")
    ap.add_argument("--name", required=True)
    ap.add_argument("--status", default="1", choices=["1", "2", "3"])
    ap.add_argument("--folder", default="")
    ap.add_argument("--media-id", default="", help="已知 media_id（upload_ima 输出的 create_media id）→ 跳过查找，直接设权限（2026-12-31）")
    ap.add_argument("--tries", type=int, default=8)
    ap.add_argument("--wait", type=int, default=8)
    a = ap.parse_args()

    mid = a.media_id.strip()
    if not mid:
        mid = find_media_retry(a.kb, a.name, a.folder, tries=a.tries, wait=a.wait)
    if not mid:
        print("::error::set_kb_access 未找到同名文件：%s" % a.name, flush=True)
        sys.exit(1)
    body = {"knowledge_base_id": a.kb, "infos": [{"media_id": mid}],
            "access_status": int(a.status)}
    if a.kb_name:
        body["kb_name"] = a.kb_name
    r = api("openapi/wiki/v1/update_knowledge_access_status", body)
    code = r.get("code", r)
    print("access_status=%s → %s | media_id=%s | resp=%s"
          % (a.status, a.name, mid, str(code)[:120]))
    if code != 0:
        print("::error::set_kb_access 设置失败 code=%s（%s）" % (code, a.name), flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
