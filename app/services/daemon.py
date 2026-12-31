"""Menyalakan dan mematikan proses pendengar Discord (Vercel Daemon) sesuai kebutuhan."""
import httpx

from app import config


def scale(count: int) -> bool:
    token, project = config.env("DAEMON_CONTROL_TOKEN"), config.env("DAEMON_PROJECT")
    if not token or not project:
        return False
    params = {"target": "production"}
    if config.env("DAEMON_TEAM_ID"):
        params["teamId"] = config.env("DAEMON_TEAM_ID")
    try:
        res = httpx.put(f"https://api.vercel.com/v1/projects/{project}/daemons/gateway/instances",
                        params=params, json={"iad1": count},
                        headers={"Authorization": f"Bearer {token}"}, timeout=15.0)
        if res.status_code != 200:
            print(f"[daemon] {res.status_code} {res.text[:200]}")
        return res.status_code == 200
    except Exception as e:
        print(f"[daemon] {e}")
        return False
