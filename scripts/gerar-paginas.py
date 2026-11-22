#!/usr/bin/env python3
"""Gera uma página por imóvel em /imovel/<código>/ (para WhatsApp e Google),
a imagem de prévia em /og/<código>.jpg, as fotos leves em /fotos/min/ (webp 480 e 1200 px),
a página 404.html e o sitemap.xml, a partir de dados/imoveis.json.
Roda sozinho no GitHub (Action "Páginas dos imóveis") sempre que o painel salva imóveis."""
import html, json, os, re, shutil, subprocess
try:
    from PIL import Image, ImageOps   # pip install pillow (o Action instala)
except ImportError:
    Image = None
from urllib.parse import quote

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://chapadaoimoveis.com.br"
os.chdir(RAIZ)

def ler(p, padrao):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao

cfg = ler("dados/config.json", {})
lista = ler("dados/imoveis.json", [])
ZAP = re.sub(r"\D", "", str(cfg.get("whatsapp") or "")) or "5567996836202"
CRECI = str(cfg.get("creci") or "14735")

# ---- mesmas regras de limpeza do site (index.html: normalizar) ----
def num(v):
    try:
        x = float(str(v if v is not None else "").replace(".", "").replace(",", "."))
        return x if x == x else 0
    except ValueError:
        return 0

def fix_cod(v):
    s = re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    m = re.match(r"^([A-Z]{2})([A-Z0-9]+)$", s)
    return m.group(1) + m.group(2).replace("O", "0") if m else s

def fix_preco(v, neg):
    return v * 1000 if neg != "Aluguel" and 0 < v < 10000 else v

def foto_ok(u):
    return bool(re.match(r"^(/fotos/|https://)[^\"'<>\s]+$", str(u or "")))

imoveis = []
validos = [i for i in (lista if isinstance(lista, list) else [])
           if isinstance(i, dict) and i.get("publicado") is not False and i.get("titulo")]
for k, i in enumerate(validos):
    neg = i.get("negocio") or "Venda"
    imoveis.append({
        "cod": fix_cod(i.get("cod")) or "IM%03d" % (k + 1),
        "titulo": str(i["titulo"]).strip(),
        "negocio": neg, "tipo": i.get("tipo") or "Casa",
        "cidade": i.get("cidade") or "Chapadão do Sul", "bairro": i.get("bairro") or "",
        "preco": fix_preco(num(i.get("preco")), neg),
        "quartos": num(i.get("quartos")), "suites": num(i.get("suites")),
        "banheiros": num(i.get("banheiros")), "vagas": num(i.get("vagas")),
        "area": num(i.get("area")), "terreno": num(i.get("terreno")),
        "financia": bool(i.get("financia")),
        "status": i.get("status") or "Disponível",
        "descricao": str(i.get("descricao") or "").strip(),
        "fotos": [f for f in (i.get("fotos") or []) if foto_ok(f)],
    })

def brl(v):
    return "R$ " + f"{int(round(v)):,}".replace(",", ".")

def inteiro(v):
    return str(int(v)) if v == int(v) else str(v).replace(".", ",")

def preco_txt(im):
    if im["preco"] <= 0:
        return "Preço sob consulta"
    return brl(im["preco"]) + ("/mês" if im["negocio"] == "Aluguel" else "")

def detalhes(im):
    d = []
    if im["quartos"]: d.append(f'{inteiro(im["quartos"])} quarto' + ("s" if im["quartos"] > 1 else ""))
    if im["suites"]: d.append(f'{inteiro(im["suites"])} suíte' + ("s" if im["suites"] > 1 else ""))
    if im["banheiros"]: d.append(f'{inteiro(im["banheiros"])} banheiro' + ("s" if im["banheiros"] > 1 else ""))
    if im["vagas"]: d.append(f'{inteiro(im["vagas"])} vaga' + ("s" if im["vagas"] > 1 else ""))
    if im["area"]: d.append(f'{inteiro(im["area"])} m² construídos')
    if im["terreno"]: d.append(f'Terreno de {inteiro(im["terreno"])} m²')
    return d

def url_foto(f):
    return f if f.startswith("https://") else SITE + f

def gerar_og(im):
    """Imagem 1200x630 para a prévia do WhatsApp/Facebook (ImageMagick ou Pillow; sem eles, usa a 1ª foto)."""
    local = next((f for f in im["fotos"] if f.startswith("/fotos/") and os.path.isfile(f[1:])), None)
    if not local:
        return url_foto(im["fotos"][0]) if im["fotos"] else SITE + "/og-image.png"
    destino = f'og/{im["cod"].lower()}.jpg'
    conv = shutil.which("magick") or (shutil.which("convert") if os.name != "nt" else None)
    os.makedirs("og", exist_ok=True)
    origem = local[1:]
    if not os.path.isfile(destino) or os.path.getmtime(destino) < os.path.getmtime(origem) or os.environ.get("REFAZER_OG"):
        if conv:
            subprocess.run([conv, origem + "[0]", "-auto-orient", "-resize", "1200x630^", "-gravity", "center",
                            "-extent", "1200x630", "-strip", "-quality", "78", destino], check=False)
        elif Image:
            try:
                with Image.open(origem) as f:
                    ImageOps.fit(ImageOps.exif_transpose(f).convert("RGB"), (1200, 630), Image.LANCZOS).save(destino, "JPEG", quality=78)
            except Exception as ex:
                print("Não consegui gerar a prévia", destino, ex)
    return SITE + "/" + destino if os.path.isfile(destino) else SITE + local

LAZY = ' loading="lazy"'
e = lambda s: html.escape(str(s), quote=True)

# ---- fotos leves: /fotos/min/<nome>-480.webp e -1200.webp (sem aumentar foto pequena) ----
LARGURAS = (480, 1200)
MIN = {}  # "/fotos/x.jpg" -> [("/fotos/min/x-480.webp", largura, altura), ...]

def gerar_min():
    if not os.path.isdir("fotos"):
        return
    if not Image:
        print("Pillow não instalado: fotos leves não geradas (o site usa a foto original)")
    os.makedirs("fotos/min", exist_ok=True)
    usados = set()
    for nome in sorted(os.listdir("fotos")):
        orig = f"fotos/{nome}"
        if not os.path.isfile(orig) or not re.search(r"\.(jpe?g|png|webp)$", nome, re.I):
            continue
        base = nome.rsplit(".", 1)[0]
        variantes = []
        for larg in LARGURAS:
            dest = f"fotos/min/{base}-{larg}.webp"
            usados.add(os.path.basename(dest))
            if not Image:
                continue
            if not os.path.isfile(dest) or os.environ.get("REFAZER_MIN"):
                try:
                    with Image.open(orig) as im:
                        im = ImageOps.exif_transpose(im).convert("RGB")
                        im.thumbnail((larg, larg * 10), Image.LANCZOS)
                        im.save(dest, "WEBP", quality=72, method=6)
                except Exception as ex:
                    print("Não consegui reduzir", orig, ex)
            if os.path.isfile(dest):
                try:
                    with Image.open(dest) as m:
                        variantes.append(("/" + dest, m.width, m.height))
                except Exception:
                    pass
        if len(variantes) == len(LARGURAS):
            MIN["/" + orig] = variantes
    if Image:  # sem Pillow não apaga nada
        for f in os.listdir("fotos/min"):
            if f.endswith(".webp") and f not in usados:
                os.remove(f"fotos/min/{f}")

def img(f, alt, sizes, lazy=True):
    """<img> com srcset das fotos leves; sem elas, usa a foto original."""
    var = MIN.get(f)
    a = f'<img src="{e(f)}" alt="{e(alt)}"'
    if var:
        a += ' srcset="' + ", ".join(f"{u} {w}w" for u, w, h in var) + f'" sizes="{sizes}"'
        a += f' width="{var[-1][1]}" height="{var[-1][2]}"'
    return a + (LAZY if lazy else "") + ' decoding="async">'

CSS = """*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f6f4ee;color:#1d2b25;line-height:1.5}
a{color:inherit}
.topo{background:#1f4d3a;color:#fff;padding:14px 18px;display:flex;align-items:center;gap:12px}
.topo a{text-decoration:none;display:flex;align-items:center;gap:12px}
.logo{width:40px;height:40px;border-radius:12px;background:#c8963e;display:grid;place-items:center;flex:none}
.topo b{display:block;font-size:18px}.topo small{color:#cfe0d6;font-size:12px}
main{max-width:860px;margin:0 auto;padding:0 0 110px}
.fotos{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;gap:6px;background:#123528}
.fotos img{flex:0 0 100%;width:100%;height:auto;aspect-ratio:4/3;object-fit:cover;scroll-snap-align:center;display:block}
.semfoto{aspect-ratio:16/9;display:grid;place-items:center;color:#cfe0d6;background:#1f4d3a}
.dica{font-size:13px;color:#5d6b64;padding:6px 18px 0}
.info{padding:18px}
.tag{display:inline-block;font-size:13px;font-weight:700;border-radius:999px;padding:3px 12px;background:#e5f4e4;color:#17663f;margin-bottom:8px}
.tag.res{background:#f9eeda;color:#8a5a00}.tag.vend{background:#fbebeb;color:#a12a2a}
.preco{font-size:30px;font-weight:800;color:#1f4d3a}
h1{font-size:22px;line-height:1.25;margin:4px 0 6px}
.local{color:#5d6b64}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
.chips span{background:#fff;border:1px solid #e3ded2;border-radius:10px;padding:6px 12px;font-size:15px}
.desc{white-space:pre-line;margin:8px 0 16px;font-size:16px}
.fin{background:#fff;border:1px solid #e3ded2;border-radius:14px;padding:14px 16px;margin:16px 0}
.fin a{font-weight:700;color:#17663f}
.cod{color:#5d6b64;font-size:13px;margin-top:10px}
.acoes{position:fixed;left:0;right:0;bottom:0;background:#fff;border-top:1px solid #e3ded2;padding:12px 16px;display:flex;gap:10px;justify-content:center}
.btn{flex:1;max-width:400px;text-align:center;text-decoration:none;font-weight:700;border-radius:999px;padding:14px 16px;min-height:48px;font-size:16px}
.zap{background:#178545;color:#fff}.zap:hover{background:#0f6b36}.ver{background:#f0ece2;color:#1f4d3a;flex:0 1 160px}
.rodape{text-align:center;color:#5d6b64;font-size:13px;padding:10px 18px}
a:focus-visible{outline:3px solid #c8963e;outline-offset:2px}
.trilha{font-size:13px;color:#5d6b64;padding:10px 18px;background:#fff;border-bottom:1px solid #e3ded2}
.trilha a{color:#17663f;font-weight:600;text-decoration:none}.trilha a:hover{text-decoration:underline}
.veja{padding:6px 18px 10px}
.veja h2{font-size:20px;color:#1f4d3a;margin:6px 0 12px}
.veja-grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
.vc{display:block;background:#fff;border:1px solid #e3ded2;border-top:4px solid #c8963e;border-radius:14px;overflow:hidden;text-decoration:none}
.vc:hover{box-shadow:0 10px 24px rgba(20,53,40,.12)}
.vc img,.vc .semfoto{width:100%;height:auto;aspect-ratio:4/3;object-fit:cover;display:grid;place-items:center}
.vc div{padding:10px 12px 12px}.vc b{display:block;color:#1f4d3a;font-size:18px}.vc span{font-size:14px;display:block}.vc small{color:#5d6b64;font-size:12px}"""

LOGO = '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#143528" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/></svg>'

ICONES = """<link rel="icon" href="/favicon.ico" sizes="32x32">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<meta name="theme-color" content="#1f4d3a">"""

def ld_anuncio(im, url, og, desc):
    endereco = {"@type": "PostalAddress", "addressLocality": im["cidade"], "addressRegion": "MS", "addressCountry": "BR"}
    if im["tipo"] in ("Casa", "Apartamento"):
        item = {"@type": "SingleFamilyResidence" if im["tipo"] == "Casa" else "Apartment", "name": im["titulo"], "address": endereco}
        if im["quartos"]: item["numberOfBedrooms"] = int(im["quartos"])
        if im["banheiros"]: item["numberOfBathroomsTotal"] = int(im["banheiros"])
        if im["area"]: item["floorSize"] = {"@type": "QuantitativeValue", "value": im["area"], "unitCode": "MTK"}
    else:  # terreno, chácara, comercial: um lugar
        item = {"@type": "Place", "name": im["titulo"], "address": endereco}
    if im["terreno"]:
        item["additionalProperty"] = {"@type": "PropertyValue", "name": "Área do terreno", "value": im["terreno"], "unitCode": "MTK"}
    disp = {"Disponível": "InStock", "Reservado": "LimitedAvailability"}.get(im["status"], "SoldOut")
    oferta = {"@type": "Offer", "url": url, "priceCurrency": "BRL", "availability": "https://schema.org/" + disp,
              "businessFunction": "http://purl.org/goodrelations/v1#" + ("LeaseOut" if im["negocio"] == "Aluguel" else "Sell"),
              "seller": {"@type": "RealEstateAgent", "name": "Marcio Veiga · CRECI-MS " + CRECI, "url": SITE + "/",
                         "telephone": "+" + ZAP},
              "itemOffered": item}
    if im["preco"] > 0:
        oferta["price"] = int(im["preco"])
    return {"@type": "RealEstateListing", "@id": url + "#anuncio", "url": url, "name": im["titulo"],
            "description": desc, "image": og, "offers": oferta}

def ld_trilha(im, url):
    itens = [("Início", SITE + "/"), ("Imóveis", SITE + "/#imoveis"), (im["cod"], url)]
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": n + 1, "name": nome, "item": link} for n, (nome, link) in enumerate(itens)]}

def capa(im, sizes):
    return img(im["fotos"][0], im["titulo"], sizes) if im["fotos"] else '<span class="semfoto">Fotos em breve</span>'

def veja_tambem(im):
    """Até 3 outros imóveis disponíveis: primeiro os do mesmo tipo, depois os de preço parecido."""
    outros = [o for o in imoveis if o["cod"] != im["cod"] and o["status"] == "Disponível"]
    outros.sort(key=lambda o: (o["tipo"] != im["tipo"], o["negocio"] != im["negocio"], abs(o["preco"] - im["preco"])))
    if not outros:
        return ""
    cards = "".join(
        f'<a class="vc" href="/imovel/{o["cod"].lower()}/">{capa(o, "(max-width: 520px) 100vw, 270px")}'
        f'<div><b>{e(preco_txt(o))}</b><span>{e(o["titulo"])}</span>'
        f'<small>{e(o["bairro"] + " · " if o["bairro"] else "")}{e(o["cidade"])} · {e(o["cod"])}</small></div></a>'
        for o in outros[:3])
    return f'<section class="veja"><h2>Veja também</h2><div class="veja-grade">{cards}</div></section>'

def pagina_404():
    """Página de 'não encontrado' com a marca: corrige /imovel/CS001/ maiúsculo e lista os imóveis."""
    disp = sorted(imoveis, key=lambda o: o["status"] != "Disponível")
    vistos, itens = set(), []
    for o in disp:
        if o["cod"] in vistos:
            continue
        vistos.add(o["cod"])
        itens.append(f'<a class="vc" href="/imovel/{o["cod"].lower()}/">{capa(o, "(max-width: 520px) 100vw, 270px")}'
                     f'<div><b>{e(preco_txt(o))}</b><span>{e(o["titulo"])}</span>'
                     f'<small>{e(o["status"]) + " · " if o["status"] != "Disponível" else ""}{e(o["cidade"])} · {e(o["cod"])}</small></div></a>')
    zap = f"https://wa.me/{ZAP}?text=" + quote("Olá Marcio! Vim pelo site chapadaoimoveis.com.br e não achei uma página.")
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Página não encontrada · Chapadão Imóveis</title>
<meta name="robots" content="noindex">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' https: data:; style-src 'unsafe-inline'; script-src 'unsafe-inline' https://static.cloudflareinsights.com; connect-src https://cloudflareinsights.com; base-uri 'none'; form-action 'none'">
<script>(function(){{var p=location.pathname,l=p.toLowerCase();if(l.indexOf("/imovel/")===0){{if(l.slice(-1)!=="/"&&l.indexOf(".")<0)l+="/";if(l!==p)location.replace(l+location.search+location.hash);}}}})();</script>
{ICONES}
<style>{CSS}
.erro{{padding:28px 18px 8px;text-align:center}}
.erro .big{{font-size:56px;font-weight:800;color:#c8963e;line-height:1}}
.erro h1{{color:#1f4d3a;margin:8px 0}}
.erro p{{color:#5d6b64;margin-bottom:16px}}
.erro .btn{{display:inline-block;margin:4px}}</style>
</head>
<body>
<header class="topo"><a href="/"><span class="logo">{LOGO}</span><span><b>Chapadão Imóveis</b><small>Marcio Veiga · CRECI-MS {e(CRECI)}</small></span></a></header>
<main>
<div class="erro">
<p class="big">404</p>
<h1>Ops! Não achei esta página.</h1>
<p>O imóvel pode ter sido vendido ou o link mudou. Veja os imóveis disponíveis ou fale comigo no WhatsApp.</p>
<a class="btn ver" href="/#imoveis">Ver todos os imóveis</a>
<a class="btn zap" href="{e(zap)}" target="_blank" rel="noopener">Chamar no WhatsApp</a>
</div>
{('<section class="veja"><h2>Imóveis no site</h2><div class="veja-grade">' + "".join(itens) + '</div></section>') if itens else ""}
<p class="rodape">Marcio Veiga · Corretor e construtor · CRECI-MS {e(CRECI)}</p>
</main>
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "6b475550a5b547d493e0ae891062e5c9"}}'></script>
</body>
</html>
"""

def pagina(im):
    cod = im["cod"]; slug = cod.lower()
    url = f"{SITE}/imovel/{slug}/"
    local = ", ".join(x for x in [im["bairro"] and f'bairro {im["bairro"]}', im["cidade"]] if x)
    det = detalhes(im)
    resumo = " · ".join([preco_txt(im)] + det[:3] + [local])
    desc_meta = (resumo + (". " + im["descricao"] if im["descricao"] else ""))[:300]
    og = gerar_og(im)
    msg = f'Olá! Vi no site o imóvel {cod} - {im["titulo"]} ({preco_txt(im)}). Ainda está disponível?'
    zap = f"https://wa.me/{ZAP}?text=" + quote(msg)
    tag = {"Reservado": '<span class="tag res">Reservado</span>', "Vendido": '<span class="tag vend">Vendido</span>',
           "Alugado": '<span class="tag vend">Alugado</span>'}.get(im["status"], f'<span class="tag">{e(im["negocio"])}</span>')
    if im["fotos"]:
        imgs = "".join(img(f, f'{im["titulo"]} - foto {n + 1}', "(max-width: 860px) 100vw, 860px", lazy=bool(n))
                       for n, f in enumerate(im["fotos"]))
        fotos = f'<div class="fotos">{imgs}</div>' + ('<p class="dica">Arraste para o lado para ver as ' + str(len(im["fotos"])) + ' fotos.</p>' if len(im["fotos"]) > 1 else "")
    else:
        fotos = '<div class="semfoto">Fotos em breve</div>'
    residencial = im["tipo"] in ("Casa", "Apartamento")
    if im["financia"] and im["negocio"] != "Aluguel":
        cond = "Aceita financiamento e FGTS." if residencial else "Aceita financiamento. Consulte as condições."
        fin = f'<div class="fin">{cond} <a href="{SITE}/#simulador">Veja quanto você consegue financiar</a></div>'
    else:
        fin = ""
    titulo_pag = f'{im["titulo"]} em {im["cidade"]}/MS · {preco_txt(im)}'
    ld = {"@context": "https://schema.org", "@graph": [ld_anuncio(im, url, og, desc_meta), ld_trilha(im, url)]}
    trilha = (f'<nav class="trilha" aria-label="Você está em"><a href="/">Início</a> › '
              f'<a href="/#imoveis">Imóveis</a> › <span aria-current="page">{e(cod)}</span></nav>')
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titulo_pag)}</title>
<meta name="description" content="{e(desc_meta)}">
<link rel="canonical" href="{url}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; img-src 'self' https: data:; style-src 'unsafe-inline'; script-src https://static.cloudflareinsights.com; connect-src https://cloudflareinsights.com; base-uri 'none'; form-action 'none'">
{ICONES}
<meta property="og:type" content="website">
<meta property="og:locale" content="pt_BR">
<meta property="og:site_name" content="Chapadão Imóveis">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{e(im["titulo"] + " · " + preco_txt(im))}">
<meta property="og:description" content="{e(resumo)}">
<meta property="og:image" content="{e(og)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")}</script>
<style>{CSS}</style>
</head>
<body>
<header class="topo"><a href="/"><span class="logo">{LOGO}</span><span><b>Chapadão Imóveis</b><small>Marcio Veiga · CRECI-MS {e(CRECI)}</small></span></a></header>
{trilha}
<main>
{fotos}
<div class="info">
{tag}
<p class="preco">{e(preco_txt(im))}</p>
<h1>{e(im["titulo"])}</h1>
<p class="local">{e(local)}</p>
{('<div class="chips">' + "".join(f"<span>{e(x)}</span>" for x in det) + "</div>") if det else ""}
{f'<p class="desc">{e(im["descricao"])}</p>' if im["descricao"] else ""}
{fin}
<p class="cod">Código {e(cod)}</p>
</div>
{veja_tambem(im)}
<p class="rodape">Marcio Veiga · Corretor e construtor · CRECI-MS {e(CRECI)}<br><a href="/">Ver todos os imóveis</a></p>
</main>
<nav class="acoes"><a class="btn ver" href="/#imovel-{slug}">Ver no site</a><a class="btn zap" href="{e(zap)}" target="_blank" rel="noopener">Chamar no WhatsApp</a></nav>
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "6b475550a5b547d493e0ae891062e5c9"}}'></script>
</body>
</html>
"""

# ---- grava as páginas e apaga as de imóveis que saíram do site ----
gerar_min()
os.makedirs("imovel", exist_ok=True)
feitos = set()
for im in imoveis:
    slug = im["cod"].lower()
    if slug in feitos:
        continue
    feitos.add(slug)
    os.makedirs(f"imovel/{slug}", exist_ok=True)
    with open(f"imovel/{slug}/index.html", "w", encoding="utf-8") as f:
        f.write(pagina(im))
for d in os.listdir("imovel"):
    if d not in feitos and os.path.isdir(f"imovel/{d}"):
        shutil.rmtree(f"imovel/{d}")
if os.path.isdir("og"):
    for f in os.listdir("og"):
        if f.endswith(".jpg") and f[:-4] not in feitos:
            os.remove(f"og/{f}")

with open("sitemap.xml", "w", encoding="utf-8") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
    f.write(f"  <url><loc>{SITE}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>\n")
    f.write(f"  <url><loc>{SITE}/guia/</loc><changefreq>monthly</changefreq><priority>0.6</priority></url>\n")
    for slug in sorted(feitos):
        f.write(f"  <url><loc>{SITE}/imovel/{slug}/</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>\n")
    f.write("</urlset>\n")

with open("404.html", "w", encoding="utf-8") as f:
    f.write(pagina_404())

print(f"{len(feitos)} páginas geradas, {len(MIN)} fotos com versão leve")
