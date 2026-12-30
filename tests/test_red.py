"""Buscar bocinas sin depender de mDNS, y guardar el celular sin teclear su IP."""
import ipaddress

import pytest
from starlette.testclient import TestClient

from midia import red
from midia.servidor import crear
from test_midia import VozFalsa

CAB = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
SALE = "eno1 00000000 0101A8C0 0003 0 0 0 00000000 0 0 0\n"
DOCKER = "docker0 000011AC 00000000 0001 0 0 0 0000FFFF 0 0 0\n"
P = {"Authorization": "Bearer " + "p" * 30}
B = {"nombre": "Bocina", "modelo": "x", "ip": "192.168.1.9", "solo_audio": True}


def rutas(tmp_path, propia):
    f = tmp_path / "route"; f.write_text(CAB + SALE + DOCKER + propia); return f


def test_red_sin_las_de_docker(tmp_path):
    assert red.red_local(rutas(tmp_path, "eno1 0001A8C0 00000000 0001 0 0 0 00FFFFFF 0 0 0\n")) == ipaddress.ip_network("192.168.1.0/24")
    assert red.red_local(rutas(tmp_path, "eno1 0000A8C0 00000000 0001 0 0 0 00FCFFFF 0 0 0\n")).num_addresses == 1024
    assert red.red_local(rutas(tmp_path, "eno1 0000A8C0 00000000 0001 0 0 0 0000FFFF 0 0 0\n"), "192.168.1.7") == ipaddress.ip_network("192.168.1.0/24")


def test_si_falla_mdns_se_busca_por_ip(monkeypatch):
    def mal(): raise OSError("Address already in use")
    monkeypatch.setattr(red, "_por_anuncios", mal); monkeypatch.setattr(red, "_por_ips", lambda: [B])
    assert red.buscar_bocinas() == [B]
    monkeypatch.setattr(red, "_por_ips", mal)
    with pytest.raises(RuntimeError, match="No pude buscar"): red.buscar_bocinas()
    monkeypatch.setattr(red, "_por_ips", lambda: []); assert red.buscar_bocinas() == []


def cliente(tmp_path, ip):
    return TestClient(crear(tmp_path, {"panel": "p" * 30}, voz=VozFalsa(tmp_path, "s", "v"), arrancar=False), client=(ip, 5000),
                      raise_server_exceptions=False)


def test_usar_este_celular(tmp_path):
    c = cliente(tmp_path, "192.168.1.33")
    assert c.post("/api/usar_este_celular", headers=P).json()["celular_ip"] == "192.168.1.33"
    for ip, h in (("127.0.0.1", {}), (".".join(["100"] * 2 + ["1", "1"]), {}), ("192.168.1.2", {"Cf-Connecting-Ip": "8.8.8.8"})):
        assert cliente(tmp_path, ip).post("/api/usar_este_celular", headers={**P, **h}).status_code == 400


def test_un_fallo_no_se_disfraza(tmp_path, monkeypatch):
    def mal(): raise RuntimeError("No pude buscar en la red: x")
    monkeypatch.setattr("midia.servidor.buscar_bocinas", mal); c = cliente(tmp_path, "192.168.1.33")
    r = c.post("/api/buscar_bocinas_en_red", headers=P); assert r.status_code == 400 and "No pude" in r.json()["error"]
    def peor(): raise KeyError("x")
    monkeypatch.setattr("midia.servidor.buscar_bocinas", peor)
    r = c.post("/api/buscar_bocinas_en_red", headers=P); assert r.status_code == 500 and r.json()["error"]
