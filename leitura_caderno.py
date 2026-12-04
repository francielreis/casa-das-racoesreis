"""Leitura assistida de caderno com OCR gratuito executado no navegador."""
import base64
import hashlib
import json
import os
import re
import unicodedata
from decimal import Decimal
from urllib.request import Request, urlopen

from flask import request, redirect, flash, session, Response
from sqlalchemy.exc import IntegrityError


def instalar(app, db, Produto, Venda, VendaGrupo, VendaGrupoItem, VendaRequisicao,
             Caixa, pagina, logado, csrf_token, agora_utc, dinheiro_decimal,
             valor_monetario_valido, dinheiro):
    class FotoCaderno(db.Model):
        __tablename__ = "foto_caderno"
        id = db.Column(db.Integer, primary_key=True)
        digest = db.Column(db.String(64), unique=True, nullable=False)
        imagem = db.Column(db.LargeBinary, nullable=False)
        mime = db.Column(db.String(30), nullable=False)
        grupo_id = db.Column(db.Integer, db.ForeignKey("venda_grupo.id"), nullable=True)
        criado_em = db.Column(db.DateTime, default=agora_utc, nullable=False)

    def normalizar(s):
        return "".join(c for c in unicodedata.normalize("NFKD", s.lower())
                       if not unicodedata.combining(c)).strip()

    def interpretar_texto(texto):
        linhas = []
        for bruta in texto.splitlines():
            bruta = bruta.strip()
            if not bruta:
                continue
            encontrado = re.match(r"^(.+?)\s+(?:R\$\s*)?(\d+[.,]\d{2}|\d{1,5})\s*$", bruta, re.I)
            if encontrado:
                linhas.append({"produto": encontrado.group(1).strip(" -:"),
                               "preco": encontrado.group(2)})
            else:
                linhas.append({"produto": bruta[:150], "preco": ""})
        return linhas[:60]

    @app.route("/caderno", methods=["GET", "POST"])
    def caderno():
        if not logado():
            return redirect("/login")
        if request.method == "GET":
            return pagina("""
            <h1>📷 Vendas pelo caderno</h1>
            <p>Abra a câmera, fotografe e confira a escrita. O reconhecimento gratuito
            acontece no seu celular; escrita cursiva pode exigir correção.</p>
            <form method="post" enctype="multipart/form-data" class="formulario" id="form-caderno">
              <input type="hidden" name="_csrf_token" value="{{ csrf_token() }}">
              <label>Foto do caderno (até 5 MB)</label>
              <input type="file" id="foto-caderno" name="foto"
                accept="image/jpeg,image/png,image/webp" capture="environment" required>
              <label>Texto reconhecido (pode corrigir antes de continuar)</label>
              <textarea id="texto-caderno" name="texto_ocr" rows="9"
                placeholder="Exemplo: Milho 90,00&#10;Farelo 50,00"></textarea>
              <p id="status-caderno" aria-live="polite">Aguardando foto.</p>
              <button type="button" id="ler-caderno">Reconhecer escrita gratuitamente</button>
              <button type="submit">Guardar foto e conferir vendas</button>
            </form>
            <script src="https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js"></script>
            <script>
            (function(){
              const botao = document.getElementById("ler-caderno");
              const arquivo = document.getElementById("foto-caderno");
              const texto = document.getElementById("texto-caderno");
              const status = document.getElementById("status-caderno");
              botao.addEventListener("click", async function(){
                if(!arquivo.files.length){status.textContent="Tire uma foto primeiro.";return;}
                if(!window.Tesseract){status.textContent="OCR indisponível. Digite as linhas manualmente.";return;}
                botao.disabled=true;
                status.textContent="Lendo a foto no celular. Aguarde...";
                try {
                  const worker=await Tesseract.createWorker("por+eng");
                  try {
                    const resultado=await worker.recognize(arquivo.files[0]);
                    texto.value=resultado.data.text || "";
                    status.textContent="Confira e corrija o texto antes de continuar.";
                  } finally {await worker.terminate();}
                } catch(e) {
                  status.textContent="Falha no reconhecimento. Digite as linhas manualmente.";
                } finally {botao.disabled=false;}
              });
            })();
            </script>""")
        foto = request.files.get("foto")
        imagem = foto.read(5 * 1024 * 1024 + 1) if foto else b""
        mime = foto.mimetype if foto else ""
        assinaturas = {"image/jpeg": (bytes.fromhex("ffd8ff"),),
                      "image/png": (bytes.fromhex("89504e470d0a1a0a"),),
                      "image/webp": (b"RIFF",)}
        if (not imagem or len(imagem) > 5 * 1024 * 1024 or
                mime not in assinaturas or
                not any(imagem.startswith(x) for x in assinaturas[mime]) or
                (mime == "image/webp" and imagem[8:12] != b"WEBP")):
            flash("Imagem inválida ou maior que 5 MB.", "erro")
            return redirect("/caderno")
        digest = hashlib.sha256(imagem).hexdigest()
        existente = FotoCaderno.query.filter_by(digest=digest).first()
        if existente and existente.grupo_id:
            flash("Esta foto já gerou uma venda. Registro duplicado bloqueado.", "erro")
            return redirect("/caderno")
        linhas = interpretar_texto(request.form.get("texto_ocr", "")[:12000])
        if not linhas:
            linhas = [{"produto": "", "preco": ""}]
        if not existente:
            existente = FotoCaderno(digest=digest, imagem=imagem, mime=mime)
            db.session.add(existente)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                existente = FotoCaderno.query.filter_by(digest=digest).first()
        produtos = Produto.query.order_by(Produto.nome).all()
        opcoes = [{"id": p.id, "nome": p.nome, "chave": normalizar(p.nome)}
                  for p in produtos]
        itens = []
        for linha in linhas:
            nome = str(linha.get("produto") or "")[:150] if isinstance(linha, dict) else ""
            preco = str(linha.get("preco") or "")[:30] if isinstance(linha, dict) else ""
            candidatos = [p for p in opcoes if p["chave"] == normalizar(nome)]
            itens.append({"nome": nome, "preco": preco,
                          "produto_id": candidatos[0]["id"] if len(candidatos) == 1 else ""})
        return pagina("""
        <h1>Conferir leitura do caderno</h1>
        <p><strong>Atenção:</strong> confirme o produto e o preço de cada linha.
        Nenhuma venda foi lançada ainda. Linhas repetidas representam unidades diferentes.</p>
        <p><a href="/caderno/foto/{{ foto_id }}" target="_blank">Ver foto original</a></p>
        <img src="/caderno/foto/{{ foto_id }}" alt="Foto do caderno" style="max-width:100%;max-height:400px;object-fit:contain">
        <p>Se a escrita não foi reconhecida, selecione o produto e digite o preço abaixo.</p>
        <form method="post" action="/caderno/confirmar" class="formulario">
        <input type="hidden" name="_csrf_token" value="{{ csrf_token() }}">
        <input type="hidden" name="foto_id" value="{{ foto_id }}">
        <div id="linhas-caderno">
        {% for item in itens %}
          <fieldset style="margin:12px 0;border:1px solid #ccc">
          <legend>Linha {{ loop.index }}: {{ item.nome }}</legend>
          <label>Produto identificado (corrija se necessário)</label>
          <select name="produto" required>
            <option value="">Selecione...</option>
            {% for p in produtos %}
            <option value="{{ p.id }}" {% if p.id == item.produto_id %}selected{% endif %}>{{ p.nome }}</option>
            {% endfor %}
          </select>
          <label>Preço anotado em R$</label>
          <input name="preco" value="{{ item.preco }}" required>
          <small>Quantidade: 1 unidade</small>
          <button type="button" onclick="this.closest('fieldset').remove()">Remover linha</button>
          </fieldset>
        {% endfor %}
        </div>
        <button type="button" id="adicionar-linha-caderno">+ Adicionar produto</button>
        <script>document.getElementById("adicionar-linha-caderno").onclick=function(){
          const lista=document.getElementById("linhas-caderno");
          const copia=lista.querySelector("fieldset").cloneNode(true);
          copia.querySelector("legend").textContent="Nova linha";
          copia.querySelector("select").value="";
          copia.querySelector('input[name="preco"]').value="";
          lista.appendChild(copia);
        };</script>
        <button type="submit" onclick="return confirm('Confirmar estas vendas à vista e baixar o estoque?')">
          Confirmar vendas à vista
        </button>
        </form>""", itens=itens, produtos=produtos, foto_id=existente.id)

    @app.route("/caderno/foto/<int:foto_id>")
    def foto_caderno(foto_id):
        if not logado():
            return redirect("/login")
        foto = db.session.get(FotoCaderno, foto_id)
        if not foto:
            return ("Foto não encontrada", 404)
        return Response(foto.imagem, mimetype=foto.mime,
                        headers={"Cache-Control": "private, no-store",
                                 "X-Content-Type-Options": "nosniff"})

    @app.route("/caderno/confirmar", methods=["POST"])
    def confirmar_caderno():
        if not logado():
            return redirect("/login")
        foto_id = request.form.get("foto_id", type=int)
        ids = request.form.getlist("produto")
        precos = request.form.getlist("preco")
        if not foto_id or not ids or len(ids) != len(precos) or len(ids) > 60:
            flash("Lista inválida.", "erro")
            return redirect("/caderno")
        try:
            foto = FotoCaderno.query.filter_by(id=foto_id).with_for_update().first()
            if not foto or foto.grupo_id:
                raise ValueError("Foto não encontrada ou já registrada.")
            quantidades = {}
            linhas = []
            for id_texto, valor in zip(ids, precos):
                pid = int(id_texto)
                texto = valor.strip().replace("R$", "").replace(" ", "")
                if "," in texto:
                    texto = texto.replace(".", "").replace(",", ".")
                preco = Decimal(texto)
                if not valor_monetario_valido(preco):
                    raise ValueError("Preço inválido. Confira todas as linhas.")
                quantidades[pid] = quantidades.get(pid, 0) + 1
                linhas.append((pid, preco))
            produtos = {}
            for pid, quantidade in sorted(quantidades.items()):
                produto = Produto.query.filter_by(id=pid).with_for_update().first()
                if not produto or Decimal(produto.estoque or 0) < quantidade:
                    raise ValueError("Produto não encontrado ou estoque insuficiente.")
                produtos[pid] = produto
            total = sum((preco for _, preco in linhas), Decimal("0"))
            agora = agora_utc()
            grupo = VendaGrupo(tipo="avista", total=total, pago=total, data=agora)
            db.session.add(grupo)
            db.session.flush()
            for pid, preco in linhas:
                produto = produtos[pid]
                custo = Decimal(produto.custo or 0)
                if not valor_monetario_valido(custo, permite_zero=True):
                    raise ValueError("Custo inválido no cadastro.")
                venda = Venda(produto_id=pid, quantidade=1, preco_unitario=preco,
                              custo_unitario=custo, total=preco, lucro=preco-custo,
                              tipo="avista", pago=preco, data=agora)
                db.session.add(venda)
                db.session.flush()
                db.session.add(VendaGrupoItem(grupo_id=grupo.id, venda_id=venda.id))
                produto.estoque = Decimal(produto.estoque) - 1
            db.session.add(Caixa(tipo="entrada",
                                 descricao="Compra #" + str(grupo.id) +
                                           " - Sem cliente - " + str(len(linhas)) + " item(ns)",
                                 valor=total, data=agora))
            foto.grupo_id = grupo.id
            db.session.commit()
            flash("Vendas do caderno registradas. Total: " + dinheiro(total), "sucesso")
            return redirect("/vendas/compra/" + str(grupo.id))
        except (ValueError, ArithmeticError, TypeError):
            db.session.rollback()
            flash("Não foi possível confirmar. Confira preços, produtos e estoque.", "erro")
        except Exception:
            db.session.rollback()
            app.logger.exception("Erro ao confirmar caderno")
            flash("Erro ao registrar. Nenhuma venda foi gravada.", "erro")
        return redirect("/caderno")
