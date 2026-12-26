import pytest

from backend.measure import evm
from tests.conftest import FakeRpc, claim_payload

TOKEN = "0x" + "1" * 40
HOLDER = "0x" + "2" * 40


def hexint(n):
    return hex(n)


def test_total_supply_math():
    rpc = FakeRpc({evm.SEL_TOTAL_SUPPLY: hexint(1_500_000 * 10**18), evm.SEL_DECIMALS: hexint(18)})
    assert evm.read_total_supply("https://rpc.example", TOKEN, transport=rpc) == pytest.approx(1_500_000)


def test_balance_encodes_holder():
    rpc = FakeRpc({evm.SEL_BALANCE_OF: hexint(250 * 10**6), evm.SEL_DECIMALS: hexint(6)})
    assert evm.read_balance("https://rpc.example", TOKEN, HOLDER, transport=rpc) == pytest.approx(250)
    data = rpc.calls[0][1]["params"][0]["data"]
    assert data == evm.SEL_BALANCE_OF + "0" * 24 + "2" * 40


@pytest.mark.parametrize("result", ["nothex", "0x" + "f" * 65, None, 12])
def test_bad_rpc_results(result):
    def transport(url, payload, timeout):
        return {"result": result}

    with pytest.raises(evm.MeasureError):
        evm.read_total_supply("https://rpc.example", TOKEN, transport=transport)


def test_rpc_error_and_bad_address():
    with pytest.raises(evm.MeasureError):
        evm.read_total_supply("https://rpc.example", TOKEN, transport=FakeRpc({}))
    with pytest.raises(evm.MeasureError):
        evm.read_total_supply("https://rpc.example", "0xnope", transport=FakeRpc({}))


def test_http_transport_needs_https():
    with pytest.raises(evm.MeasureError):
        evm._http_transport("http://rpc.example", {}, 1)


def test_measure_endpoint(client, auth, fake_rpc, monkeypatch):
    monkeypatch.setenv("RPC_URL_ETHEREUM", "https://rpc.example/key-123")
    fake_rpc.results.update({evm.SEL_TOTAL_SUPPLY: hexint(1_200_000 * 10**18), evm.SEL_DECIMALS: hexint(18)})
    c = client.post(
        "/api/admin/claims", json=claim_payload(metric="erc20_total_supply", token_address=TOKEN), headers=auth
    ).json()
    r = client.post(f"/api/admin/claims/{c['id']}/measure", json={}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["measured_value"] == pytest.approx(1_200_000)
    assert body["verdict"] == "partly_matches"
    assert "key-123" not in r.text  # the endpoint is never shown


def test_measure_needs_endpoint_and_metric(client, auth, monkeypatch):
    monkeypatch.delenv("RPC_URL_ETHEREUM", raising=False)
    manual = client.post("/api/admin/claims", json=claim_payload(), headers=auth).json()
    assert client.post(f"/api/admin/claims/{manual['id']}/measure", json={}, headers=auth).status_code == 400
    auto = client.post(
        "/api/admin/claims",
        json=claim_payload(slug="auto-one", metric="erc20_total_supply", token_address=TOKEN),
        headers=auth,
    ).json()
    assert client.post(f"/api/admin/claims/{auto['id']}/measure", json={}, headers=auth).status_code == 400
    monkeypatch.setenv("RPC_URL_ETHEREUM", "http://not-https.example")
    assert client.post(f"/api/admin/claims/{auto['id']}/measure", json={}, headers=auth).status_code == 400
