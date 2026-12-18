import json

from cli import sesc_poc
from integrations import firecrawl


def test_render_and_check_one_local_sesc_job(monkeypatch, tmp_path):
    output = tmp_path / "sesc.json"
    monkeypatch.setattr(sesc_poc, "OUTPUT", output)
    listing = """
    <a href="/vaga/vagas-disponiveis/1/2/3/4"><h3>Assistente</h3><h3>Porto Alegre</h3><h3>Senac</h3></a>
    <a href="/vaga/vagas-disponiveis/1/2/3/5"><h3>Professor</h3><h3>Canoas</h3><h3>SESC</h3></a>
    <a href="https://example.org/vaga/vagas-disponiveis/1/2/3/6"><h3>Outra</h3><h3>Porto Alegre</h3><h3>SESC</h3></a>
    <a href="/vaga/vagas-disponiveis/1/2/3/7"><h3>Caixa</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>
    """
    detail = """
    <h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Vaga PCD</h2>
    <h2>Código</h2><h3>123</h3><h2>Cargo</h2><h3>Caixa</h3>
    <h2>Cidade</h2><h3>Porto Alegre</h3><h2>Divulgação</h2><h3>17/12/2026</h3>
    <h2>Remuneração:</h2><h3>R$ 1.751,05</h3><h2>Horário:</h2><h3>Manhã<br>Tarde</h3>
    """

    def post(endpoint, payload):
        assert endpoint == "scrape"
        assert payload["formats"] == ["html"] and payload["waitFor"] == 5000
        url = payload["url"]
        assert url in (
            sesc_poc.LISTING,
            "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1/2/3/7",
        )
        return {
            "metadata": {"url": url, "statusCode": 200},
            "html": listing if url == sesc_poc.LISTING else detail,
        }

    monkeypatch.setattr(firecrawl, "_post", post)
    assert sesc_poc.main() == 0
    report = json.loads(output.read_text())
    assert report["cards"] == 3 and report["sesc_porto_alegre"] == 1
    (job,) = report["jobs"]
    assert job["external_id"] == "123" and job["pcd_label"]
    assert job["remuneration"] == "R$ 1.751,05" and job["schedule"] == "Manhã Tarde"
    assert job["published_on"] == "2026-12-17" and job["requirements"] is None

    detail = detail.replace("Caixa", "Professor")
    assert sesc_poc.main() == 1
    listing = "<p>Carregando vagas</p>"
    assert sesc_poc.main() == 1
    assert json.loads(output.read_text()) == report
