import io
from decimal import Decimal
from app import app, db, Produto, Venda, Caixa

with app.app_context():
    db.drop_all()
    db.create_all()
    p = Produto(nome="Milho", categoria="Racoes", unidade="saco",
                custo=Decimal("70"), preco=Decimal("100"),
                estoque=Decimal("10"), estoque_minimo=Decimal("1"))
    db.session.add(p)
    db.session.commit()
    pid = p.id

cliente = app.test_client()
with cliente.session_transaction() as sess:
    sess["logado"] = True
    sess["_csrf_token"] = "t" * 40

pagina = cliente.get("/caderno")
assert pagina.status_code == 200, pagina.status_code
assert b'capture="environment"' in pagina.data
assert b'tesseract' in pagina.data.lower()
foto = bytes.fromhex("ffd8ff") + b"foto-teste"
resp = cliente.post("/caderno", data={
    "_csrf_token": "t" * 40,
    "texto_ocr": "Milho 90,00\nMilho 85,00",
    "foto": (io.BytesIO(foto), "pagina.jpg", "image/jpeg")
}, content_type="multipart/form-data")
assert resp.status_code == 200, (resp.status_code, resp.data[:300])
assert b'90,00' in resp.data and b'85,00' in resp.data
import re
foto_id = int(re.search(rb'name="foto_id" value="(\d+)"', resp.data).group(1))
resp = cliente.post("/caderno/confirmar", data={
    "_csrf_token": "t" * 40, "foto_id": str(foto_id),
    "produto": [str(pid), str(pid)], "preco": ["90,00", "85,00"]
})
assert resp.status_code in (302, 303), resp.status_code
with app.app_context():
    assert Venda.query.count() == 2
    assert Decimal(db.session.get(Produto, pid).estoque) == Decimal("8")
    assert Decimal(db.session.get(Produto, pid).preco) == Decimal("100")
    assert sum(Decimal(x.valor) for x in Caixa.query.all()) == Decimal("175")
resp = cliente.post("/caderno/confirmar", data={
    "_csrf_token": "t" * 40, "foto_id": str(foto_id),
    "produto": [str(pid)], "preco": ["90,00"]
})
with app.app_context():
    assert Venda.query.count() == 2, "Foto duplicada registrou venda"
print("Teste de camera, revisao, caixa, estoque e duplicidade passou.")
