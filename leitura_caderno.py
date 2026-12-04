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
            pago = bool(re.search(r"\b(?:PG|PAGO)\b", bruta, re.I))
            limpa = re.sub(r"\b(?:PG|PAGO)\b", "", bruta, flags=re.I).strip()
            quantidade = "1"
            inicio = re.match(r"^(\d+(?:[.,]\d{1,3})?)\s*(?:KG|KGS|UN|UND|SACOS?)?\s+(.+)$", limpa, re.I)
            if inicio:
                quantidade, limpa = inicio.group(1), inicio.group(2)
            fim = re.match(r"^(.+?)\s+(?:R\$\s*)?(\d+(?:[.,]\d{2})?)\s*$", limpa, re.I)
            if fim:
                nome, preco = fim.group(1).strip(" -:"), fim.group(2)
            else:
                nome, preco = limpa[:150], ""
            if nome:
                linhas.append({"produto": nome[:150], "preco": preco,
                               "quantidade": quantidade, "pago": pago})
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
                placeholder="Exemplo: 2 FEIJÃO 180 PG&#10;1 MILHO 90 PG"></textarea>
              <p id="status-caderno" aria-live="polite">Aguardando foto.</p>
              <button type="button" id="ler-caderno">Reconhecer escrita gratuitamente</button>
              <button type="button" id="caderno-ia-pagina">Ler página inteira com IA (experimental)</button>
              <p id="caderno-pagina-status" aria-live="polite">A leitura da página inteira é experimental. Confira todos os valores antes de confirmar.</p>
              <details style="margin:12px 0">
                <summary><strong>Testar IA para letra manuscrita (experimental)</strong></summary>
                <p>Escolha a foto e marque com o dedo uma linha escrita por vez.
                A IA gratuita é executada no celular e pode baixar centenas de MB.
                Pode ser lenta, falhar ou confundir palavras em português. Use Wi-Fi e confira tudo.</p>
                <canvas id="caderno-corte" style="width:100%;max-width:600px;touch-action:none;border:1px solid #999"></canvas>
                <p id="caderno-ia-status" aria-live="polite">Selecione uma foto e marque uma linha.</p>
                <button type="button" id="caderno-ia-ler">Reconhecer linha marcada com IA</button>
              </details>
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
            </script>
            <script type="module">
            const foto=document.getElementById("foto-caderno");
            const canvas=document.getElementById("caderno-corte");
            const status=document.getElementById("caderno-ia-status");
            const botao=document.getElementById("caderno-ia-ler");
            const textarea=document.getElementById("texto-caderno");
            const ctx=canvas.getContext("2d");
            let img=null, inicio=null, selecao=null, modelo=null;
            function desenhar(){
              if(!img)return;
              ctx.clearRect(0,0,canvas.width,canvas.height);
              ctx.drawImage(img,0,0,canvas.width,canvas.height);
              if(selecao){
                const y=Math.min(selecao[0],selecao[1]), h=Math.abs(selecao[1]-selecao[0]);
                ctx.fillStyle="rgba(20,120,255,.18)";
                ctx.fillRect(0,y,canvas.width,h);
                ctx.strokeStyle="#0065e8";ctx.lineWidth=3;
                ctx.strokeRect(0,y,canvas.width,h);
              }
            }
            foto.addEventListener("change",()=>{
              img=null;selecao=null;canvas.width=1;canvas.height=1;
              if(!foto.files[0])return;
              const url=URL.createObjectURL(foto.files[0]);
              const nova=new Image();
              nova.onload=()=>{
                URL.revokeObjectURL(url);img=nova;
                const escala=Math.min(1,1000/nova.naturalWidth,1400/nova.naturalHeight);
                canvas.width=Math.round(nova.naturalWidth*escala);
                canvas.height=Math.round(nova.naturalHeight*escala);
                desenhar();status.textContent="Arraste o dedo sobre uma linha escrita.";
              };
              nova.onerror=()=>{URL.revokeObjectURL(url);status.textContent="Não foi possível abrir a foto."};
              nova.src=url;
            });
            function yDoToque(e){
              const r=canvas.getBoundingClientRect();
              return Math.max(0,Math.min(canvas.height,(e.clientY-r.top)*canvas.height/r.height));
            }
            canvas.addEventListener("pointerdown",e=>{
              if(!img)return;
              canvas.setPointerCapture(e.pointerId);inicio=yDoToque(e);
              selecao=[inicio,inicio];desenhar();
            });
            canvas.addEventListener("pointermove",e=>{
              if(inicio===null)return;
              selecao=[inicio,yDoToque(e)];desenhar();
            });
            canvas.addEventListener("pointerup",e=>{
              if(inicio===null)return;
              selecao=[inicio,yDoToque(e)];inicio=null;desenhar();
            });
            const paginaBotao=document.getElementById("caderno-ia-pagina");
            const paginaStatus=document.getElementById("caderno-pagina-status");
            async function obterModelo(){
              if(!modelo){
                const lib=await import("https://cdn.jsdelivr.net/npm/@xenova/transformers@2.17.2");
                modelo=await lib.pipeline("image-to-text","Xenova/trocr-small-handwritten",{
                  progress_callback:p=>{
                    if(p.status==="progress"&&p.progress!==undefined)
                      paginaStatus.textContent="Baixando IA: "+Math.round(p.progress)+"%";
                  }
                });
              }
              return modelo;
            }
            function separarLinhas(){
              // Detectar faixas com tinta escura, sem enviar a foto a servidores.
              const w=canvas.width,h=canvas.height;
              const data=ctx.getImageData(0,0,w,h).data;
              const contagem=[];
              const passo=Math.max(1,Math.floor(w/500));
              for(let y=0;y<h;y++){
                let escuros=0, amostras=0;
                for(let x=0;x<w;x+=passo){
                  const i=(y*w+x)*4;
                  const brilho=(data[i]*299+data[i+1]*587+data[i+2]*114)/1000;
                  if(brilho<125)escuros++;
                  amostras++;
                }
                contagem.push(escuros/amostras);
              }
              // Ruído e pautas isoladas não devem produzir linhas artificiais.
              const suavizada=contagem.map((_,y)=>{
                let total=0,n=0;
                for(let k=Math.max(0,y-2);k<=Math.min(h-1,y+2);k++){total+=contagem[k];n++;}
                return total/n;
              });
              const ativa=suavizada.map(v=>v>0.012);
              const faixas=[];let comeco=-1;
              for(let y=0;y<=h;y++){
                if(y<h&&ativa[y]&&comeco<0)comeco=y;
                if((y===h||!ativa[y])&&comeco>=0){
                  if(y-comeco>=4)faixas.push([comeco,y]);
                  comeco=-1;
                }
              }
              const juntas=[];
              const distancia=Math.max(5,Math.round(h*.008));
              for(const f of faixas){
                const anterior=juntas[juntas.length-1];
                if(anterior&&f[0]-anterior[1]<=distancia)anterior[1]=f[1];
                else juntas.push([...f]);
              }
              return juntas.filter(f=>f[1]-f[0]>=Math.max(8,h*.006))
                .slice(0,40).map(f=>[Math.max(0,f[0]-6),Math.min(h,f[1]+6)]);
            }
            paginaBotao.addEventListener("click",async()=>{
              if(!img){paginaStatus.textContent="Tire uma foto primeiro.";return;}
              paginaBotao.disabled=true;
              try{
                paginaStatus.textContent="Preparando leitura da página...";
                const faixas=separarLinhas();
                if(!faixas.length)throw new Error("Nenhuma linha detectada");
                const reconhecedor=await obterModelo();
                const reconhecidas=[];
                for(let i=0;i<faixas.length;i++){
                  const [y,fim]=faixas[i];
                  paginaStatus.textContent="Lendo linha "+(i+1)+" de "+faixas.length+"...";
                  const corte=document.createElement("canvas");
                  corte.width=canvas.width;corte.height=fim-y;
                  corte.getContext("2d").drawImage(canvas,0,y,canvas.width,fim-y,0,0,canvas.width,fim-y);
                  const resposta=await reconhecedor(corte.toDataURL("image/png"));
                  const linha=(resposta?.[0]?.generated_text||"").trim();
                  if(linha)reconhecidas.push(linha);
                }
                if(!reconhecidas.length)throw new Error("Nenhuma escrita reconhecida");
                textarea.value=reconhecidas.join("\\n");
                paginaStatus.textContent=reconhecidas.length+" linhas reconhecidas. Confira produtos, quantidades, valores e PG antes de guardar a foto.";
              }catch(e){
                paginaStatus.textContent="Não foi possível ler a página inteira. Use a leitura por linha ou digite o texto.";
              }finally{paginaBotao.disabled=false;}
            });
            botao.addEventListener("click",async()=>{
              if(!img||!selecao||Math.abs(selecao[1]-selecao[0])<8){
                status.textContent="Marque uma linha inteira na foto primeiro.";return;
              }
              botao.disabled=true;
              try{
                status.textContent="Carregando IA de escrita manuscrita. Pode demorar bastante no celular...";
                if(!modelo){
                  await obterModelo();
                }
                const y=Math.floor(Math.min(...selecao));
                const altura=Math.ceil(Math.abs(selecao[1]-selecao[0]));
                const corte=document.createElement("canvas");
                corte.width=canvas.width;corte.height=altura;
                corte.getContext("2d").drawImage(canvas,0,y,canvas.width,altura,0,0,canvas.width,altura);
                status.textContent="Interpretando a linha. Aguarde...";
                const resultado=await modelo(corte.toDataURL("image/png"));
                const lido=(resultado?.[0]?.generated_text||"").trim();
                if(!lido)throw new Error("Nenhum texto identificado");
                textarea.value+=(textarea.value.trim()?"\\n":"")+lido;
                status.textContent="Linha adicionada: "+lido+". Confira e corrija antes de registrar.";
              }catch(e){
                status.textContent="A IA não conseguiu ler esta linha neste celular. Use a correção manual.";
              }finally{botao.disabled=false;}
            });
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
            itens.append({"nome": nome, "preco": preco, "quantidade": linha.get("quantidade", "1"), "pago": linha.get("pago", False),
                          "produto_id": candidatos[0]["id"] if len(candidatos) == 1 else ""})
        return pagina("""
        <h1>Conferir leitura do caderno</h1>
        <p><strong>Atenção:</strong> confirme o produto e o preço de cada linha.
        Nenhuma venda foi lançada ainda. O valor anotado é o TOTAL da linha, não o preço por unidade.</p>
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
          <label>Quantidade vendida</label>
          <input name="quantidade" inputmode="decimal" value="{{ item.quantidade }}" required>
          <label>Pagamento</label>
          <select name="pagamento" required>
            <option value="">Selecione...</option>
            <option value="pago" {% if item.pago %}selected{% endif %}>Pago (PG)</option>
            <option value="fiado">Fiado (registre pelo menu Fiado)</option>
          </select>
          <label>Valor TOTAL anotado em R$</label>
          <input name="preco" value="{{ item.preco }}" required>
          <small>Exemplo: 2 sacos por R$ 180,00 = R$ 90,00 por saco.</small>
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
          copia.querySelector('input[name="quantidade"]').value="1";
          copia.querySelector('select[name="pagamento"]').value="";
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
        quantidades_texto = request.form.getlist("quantidade")
        pagamentos = request.form.getlist("pagamento")
        if (not foto_id or not ids or len(ids) > 60 or
                not (len(ids) == len(precos) == len(quantidades_texto) == len(pagamentos))):
            flash("Lista inválida.", "erro")
            return redirect("/caderno")
        try:
            foto = FotoCaderno.query.filter_by(id=foto_id).with_for_update().first()
            if not foto or foto.grupo_id:
                raise ValueError("Foto não encontrada ou já registrada.")
            quantidades = {}
            linhas = []
            for id_texto, valor, quantidade_texto, pagamento in zip(ids, precos, quantidades_texto, pagamentos):
                if pagamento != "pago":
                    raise ValueError("Confirme pagamento. Registre fiado com cliente pelo menu Fiado.")
                qtd = Decimal(quantidade_texto.strip().replace(",", "."))
                if not qtd.is_finite() or qtd <= 0 or qtd > 999999 or qtd != qtd.quantize(Decimal("0.001")):
                    raise ValueError("Quantidade inválida.")
                pid = int(id_texto)
                texto = valor.strip().replace("R$", "").replace(" ", "")
                if "," in texto:
                    texto = texto.replace(".", "").replace(",", ".")
                preco = Decimal(texto)
                if not valor_monetario_valido(preco):
                    raise ValueError("Preço inválido. Confira todas as linhas.")
                quantidades[pid] = quantidades.get(pid, Decimal("0")) + qtd
                linhas.append((pid, qtd, preco))
            produtos = {}
            for pid, quantidade in sorted(quantidades.items()):
                produto = Produto.query.filter_by(id=pid).with_for_update().first()
                if not produto or Decimal(produto.estoque or 0) < quantidade:
                    raise ValueError("Produto não encontrado ou estoque insuficiente.")
                produtos[pid] = produto
            total = sum((preco for _, _, preco in linhas), Decimal("0"))
            agora = agora_utc()
            grupo = VendaGrupo(tipo="avista", total=total, pago=total, data=agora)
            db.session.add(grupo)
            db.session.flush()
            for pid, qtd, preco in linhas:
                produto = produtos[pid]
                custo = Decimal(produto.custo or 0)
                if not valor_monetario_valido(custo, permite_zero=True):
                    raise ValueError("Custo inválido no cadastro.")
                preco_unitario = (preco / qtd).quantize(Decimal("0.01"))
                venda = Venda(produto_id=pid, quantidade=qtd, preco_unitario=preco_unitario,
                              custo_unitario=custo, total=preco, lucro=preco-(custo*qtd),
                              tipo="avista", pago=preco, data=agora)
                db.session.add(venda)
                db.session.flush()
                db.session.add(VendaGrupoItem(grupo_id=grupo.id, venda_id=venda.id))
                produto.estoque = Decimal(produto.estoque) - qtd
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
