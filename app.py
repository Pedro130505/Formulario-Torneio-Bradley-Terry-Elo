"""
Aplicação Principal FastAPI - Sistema de Torneio Bradley-Terry / Elo.
Mercado em Conexão (UFMG) - Brindes e Temas de Palestras por Engenharia.
"""
import os
import io
import datetime
import hashlib
from typing import Optional

import uvicorn
from fastapi import FastAPI, Request, HTTPException, Query, Form
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from database import (
    init_db,
    get_all_items,
    get_item_by_id,
    get_recent_duels,
    get_all_participants,
    get_stats,
    add_item,
    toggle_item_status,
    reset_ratings,
    get_connection,
    get_admin_username,
    set_admin_username,
    get_admin_password,
    set_admin_password,
    save_inscricao,
    check_duplicate_inscrito,
    save_grade_palestras,
    get_grade_palestras_ranking,
    get_all_inscritos,
    get_inscrito_by_uid,
    EXCEL_PATH
)
from tournament import get_next_matchup, process_vote, get_enriched_leaderboard
from exporter import generate_excel_report
from models import VotoRequest, ItemCreate, ItemUpdate, InscricaoFormRequest, GradePalestrasRequest

# Eixos e Temas Oficiais para a Etapa 3: "Monte sua Grade de Palestras" (escolha 5 de 12)
GRADE_PALESTRAS_EIXOS = [
    {
        "id": "eixo1",
        "eixo": "Eixo 1: Entrada no Mercado & Processos Seletivos",
        "cor": "#024c76",
        "temas": [
            "Como transformar experiências de extensão, EJ e atlética em argumentos fortes de entrevista",
            "Estágio em multinacional vs. startup: como escolher onde acelerar o início da carreira",
            "Currículo e LinkedIn na era dos filtros de IA: como passar da triagem automatizada"
        ]
    },
    {
        "id": "eixo2",
        "eixo": "Eixo 2: Dados, Inteligência Artificial & Tecnologia Aplicada",
        "cor": "#0f766e",
        "temas": [
            "Como empresas reais usam IA generativa na rotina (além do básico de chat)",
            "Do Excel ao Python e SQL: o kit mínimo de dados exigido hoje em áreas de negócios"
        ]
    },
    {
        "id": "eixo3",
        "eixo": "Eixo 3: Negócios, Estratégia & Finanças Corporativas",
        "cor": "#b45309",
        "temas": [
            "Como resolver um business case do zero: o raciocínio estruturado das consultorias",
            "Gestão de Produto (PM): como times decidem o que construir e medir sucesso"
        ]
    },
    {
        "id": "eixo4",
        "eixo": "Eixo 4: Operações, Indústria & Sustentabilidade (ESG)",
        "cor": "#15803d",
        "temas": [
            "Cadeia de suprimentos sob pressão: logística, compras e gestão de crises globais",
            "Transição energética e descarbonização na prática: negócios verdes além do discurso",
            "Economia circular e inovação social: como transformar resíduos e impacto em modelo de negócio"
        ]
    },
    {
        "id": "eixo5",
        "eixo": "Eixo 5: Habilidades Comportamentais, Liderança & Futuro do Trabalho",
        "cor": "#6d28d9",
        "temas": [
            "Comunicação executiva: como apresentar ideias complexas para diretores em 5 minutos",
            "Saúde mental, cobrança por performance e limites no início da vida corporativa"
        ]
    }
]

# Cria diretórios de templates e static se não existirem
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "css"), exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "js"), exist_ok=True)
os.makedirs(os.path.join(STATIC_DIR, "img"), exist_ok=True)

BASE_PATH = (os.environ.get("BASE_PATH") or os.environ.get("APP_BASE_PATH") or "").rstrip("/")

app = FastAPI(
    title="Mercado em Conexão - Gamificação & Torneio Elo",
    description="Sistema integrado de cadastro de estudantes, duelos pareados Bradley-Terry para brindes e palestras por engenharia",
    version="3.0.0"
)

# Monta arquivos estáticos e templates Jinja2
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["base_path"] = BASE_PATH

ADMIN_COOKIE_NAME = "torneio_admin_session"


def _build_admin_token(usuario: str, senha: str) -> str:
    return hashlib.sha256(f"{usuario.strip().lower()}:{senha.strip()}".encode()).hexdigest()


def is_admin_authenticated(request: Request) -> bool:
    """Verifica se a sessão do administrador está ativa e válida via cookie seguro."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        return False
    expected = _build_admin_token(get_admin_username(), get_admin_password())
    return token == expected


@app.on_event("startup")
def startup_event():
    """Inicializa banco SQLite e aplica migrações automáticas."""
    init_db()


# ==========================================
# ROTAS PÚBLICAS DO RESPONDENTE (USUÁRIO)
# ==========================================

@app.get("/", response_class=HTMLResponse)
async def page_principal(
    request: Request,
    iniciativa: Optional[str] = None,
    canal: Optional[str] = None,
    uid: Optional[str] = None
):
    """
    Página do usuário comum:
    1. Formulário oficial do evento com lista fiel de Engenharias e 'Outros'.
    2. Duelos limpos de Brindes (apenas foto + nome + botão).
    3. Duelos limpos de Temas de Palestras filtrados pelo curso do respondente.
    4. Conclusão da participação.
    Sem acesso a rankings, IDs, notas ou funções administrativas.
    """
    iniciativa_final = iniciativa or canal or "Geral"
    admin_logged = is_admin_authenticated(request)

    # Lista oficial de engenharias UFMG mapeada a partir dos dados do formulário oficial
    engenharias_ufmg = [
        "Engenharia Aeroespacial",
        "Engenharia Ambiental",
        "Engenharia Civil",
        "Engenharia de Computação",
        "Engenharia de Controle e Automação",
        "Engenharia de Materiais",
        "Engenharia de Minas",
        "Engenharia de Produção",
        "Engenharia de Sistemas",
        "Engenharia Elétrica",
        "Engenharia Mecânica",
        "Engenharia Metalúrgica",
        "Engenharia Química",
        "Ciência da Computação",
        "Ciência de Dados",
        "Sistemas de Informação",
        "Matemática",
        "Física",
        "Estatística",
        "Área da Saúde",
        "Administração",
        "Ciências Econômicas",
        "Ciências Contábeis",
        "Direito",
        "Psicologia",
        "Comunicação Social / Relações Públicas",
        "Ciências Sociais / Humanidades",
        "Outros Cursos"
    ]

    # Lista consolidada de 51 Projetos de Extensão, Empresas Juniores e Equipes de Competição
    # (excluindo as iniciativas que ainda estão em Prospecção, mantendo Inconfidentes Baja - UFOP)
    projetos_extensao_ufmg = [
        "Aero Jr",
        "Apical Jr",
        "Ativa",
        "Autobotz UFMG",
        "Avant UFMG",
        "Baja UFMG",
        "CEFAST Aerodesign",
        "CEFAST Aerospace",
        "CEFAST Baja SAE",
        "Commit Jr - CEFET-MG",
        "CPE Jr",
        "Cria UFMG",
        "Czar Space",
        "ECOFET",
        "Emas Jr",
        "Enactus UFMG",
        "EngeMat - CEFET-MG",
        "Engenharia Solidária (EngSol)",
        "EstatMG",
        "Estrada Real Baja UFOP",
        "Farmácia Jr",
        "Fênix UFMG - Estudos Astronáuticos",
        "Finance Club",
        "Fórmula UFMG",
        "Hippocampus Jr",
        "Ideia Jr",
        "iJunior",
        "Indérios",
        "JusConsult Jr - UFOP",
        "LAFT UFMG",
        "LMN - Liga de Mercado e Negócios UFMG",
        "Meta EJ - UFU",
        "Milhagem UFMG",
        "Minas Jr",
        "Mude Jr",
        "Mult Jr",
        "Neuro Dynamics",
        "Pi Júnior",
        "PJ",
        "Psix Consultoria Júnior (PUC)",
        "PUC Jr",
        "RH Jr",
        "Solucione UFMG",
        "Sonus",
        "Sucatão UFOP",
        "Tesla UFMG",
        "Trama Jr",
        "Transformare Jr",
        "Uai Sô Fly",
        "UCJ",
        "UFMG HUB"
    ]

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "iniciativa": iniciativa_final,
            "canal": iniciativa_final,
            "uid": uid or "",
            "engenharias": engenharias_ufmg,
            "projetos_extensao": projetos_extensao_ufmg,
            "grade_eixos": GRADE_PALESTRAS_EIXOS,
            "is_admin": admin_logged
        }
    )


# ==========================================
# ENDPOINTS DE FORMULÁRIO E INSCRIÇÃO
# ==========================================

@app.post("/api/inscricao")
async def api_salvar_inscricao(dados: InscricaoFormRequest):
    """Valida e armazena os dados do estudante informados no formulário oficial."""
    try:
        # Validação de e-mail básica
        if "@" not in dados.email or "." not in dados.email:
            raise HTTPException(status_code=400, detail="Por favor, informe um endereço de e-mail válido.")

        # Validação do limite de fatores de estágio
        if len(dados.fatores_estagio) > 3:
            raise HTTPException(status_code=400, detail="Selecione no máximo 3 fatores que mais chamam atenção.")

        # Validação obrigatória do campo de empresas desejadas
        if not dados.empresas_desejadas or len(dados.empresas_desejadas.strip()) < 3:
            raise HTTPException(
                status_code=400,
                detail="Por favor, informe quais empresas ou setores você gostaria que tivessem mais presença na UFMG."
            )

        # Validação do limite de temas de palestra / painel (máx 3)
        if len(dados.temas_painel) > 3:
            raise HTTPException(status_code=400, detail="Selecione no máximo 3 temas de palestras ou painéis.")

        # Bloqueio de resposta duplicada: mesma pessoa (e-mail ou telefone) só pode responder 1 vez
        dup_msg = check_duplicate_inscrito(dados.email, dados.telefone)
        if dup_msg:
            raise HTTPException(status_code=409, detail=dup_msg)

        save_inscricao(dados.dict())
        return {
            "status": "ok",
            "mensagem": "Inscrição validada com sucesso!",
            "uid": dados.uid,
            "nome": dados.nome,
            "curso": dados.curso,
            "iniciativa": dados.iniciativa
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar inscrição: {str(e)}")


@app.post("/api/grade-palestras")
async def api_salvar_grade_palestras(payload: GradePalestrasRequest):
    """Salva os 5 temas de palestras escolhidos pelo estudante para montar sua grade."""
    try:
        temas_unicos = list(dict.fromkeys([t.strip() for t in payload.temas if t.strip()]))
        if len(temas_unicos) != 5:
            raise HTTPException(status_code=400, detail="Selecione exatamente 5 temas diferentes para montar sua grade.")
        save_grade_palestras(payload.uid, temas_unicos)
        return {
            "status": "ok",
            "mensagem": "Sua grade de 5 palestras foi salva com sucesso!",
            "temas": temas_unicos
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao salvar grade de palestras: {str(e)}")


@app.get("/api/inscricao/{uid}")
async def api_obter_inscricao(uid: str):
    """Recupera o cadastro do estudante pelo UID para manter a sessão ativa."""
    inscrito = get_inscrito_by_uid(uid)
    if inscrito:
        return {"status": "ok", "encontrado": True, "inscrito": inscrito}
    return {"status": "ok", "encontrado": False}


# ==========================================
# ENDPOINTS DE DUELOS (BRINDES E PALESTRAS)
# ==========================================

@app.get("/api/proximo-par")
async def api_proximo_par(
    uid: str = Query(...),
    canal: str = Query("geral"),
    categoria: str = Query("brinde"),
    curso: Optional[str] = Query(None)
):
    """
    Retorna o próximo confronto equilibrado no modelo Bradley-Terry.
    - categoria='brinde': retorna 2 brindes com fotos de alta qualidade.
    - categoria='palestra': retorna 2 temas filtrados de acordo com o curso do aluno.
    - Garante que a mesma combinação nunca seja repetida para o mesmo UID.
    """
    try:
        resultado = get_next_matchup(
            uid=uid,
            canal=canal,
            categoria=categoria,
            curso=curso
        )
        return resultado
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/voto")
async def api_registrar_voto(voto: VotoRequest):
    """Registra o voto do participante e recalcula o Elo dinamicamente."""
    try:
        resultado = process_vote(
            uid=voto.uid,
            canal=voto.canal or "geral",
            categoria=voto.categoria or "brinde",
            item_a_id=voto.item_a_id,
            item_b_id=voto.item_b_id,
            vencedor_id=voto.vencedor_id,
            tempo_resposta_ms=voto.tempo_resposta_ms
        )
        return resultado
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==========================================
# AUTENTICAÇÃO DO ADMINISTRADOR
# ==========================================

@app.get("/login", response_class=HTMLResponse)
async def page_login(request: Request, error: str = ""):
    """Tela de login com senha para a área administrativa."""
    if is_admin_authenticated(request):
        return RedirectResponse(url=f"{BASE_PATH}/admin", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": error, "is_admin": False}
    )


@app.post("/login")
async def do_login(request: Request, usuario: str = Form(...), senha: str = Form(...)):
    """Valida login e senha de administrador e cria o cookie de sessão."""
    current_user = get_admin_username()
    current_pass = get_admin_password()
    if usuario.strip().lower() == current_user.strip().lower() and senha.strip() == current_pass.strip():
        token = _build_admin_token(current_user, current_pass)
        response = RedirectResponse(url=f"{BASE_PATH}/admin", status_code=303)
        response.set_cookie(key=ADMIN_COOKIE_NAME, value=token, max_age=86400 * 7, httponly=True, path=BASE_PATH or "/")
        return response
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": "Login ou senha incorretos. Tente novamente.", "is_admin": False}
    )


@app.get("/logout")
async def do_logout():
    """Encerra a sessão do administrador."""
    response = RedirectResponse(url=f"{BASE_PATH}/", status_code=303)
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path=BASE_PATH or "/")
    return response


# ==========================================
# PAINEL RESTRITO DO ADMINISTRADOR (COM SENHA)
# ==========================================

@app.get("/admin", response_class=HTMLResponse)
async def page_admin(request: Request):
    """Painel de Gestão protegido por senha com KPIs, inscrições, ranking e auditoria."""
    if not is_admin_authenticated(request):
        return RedirectResponse(url=f"{BASE_PATH}/login", status_code=303)

    stats = get_stats()
    leaderboard_brindes = get_enriched_leaderboard(categoria="brinde")
    leaderboard_palestras = get_enriched_leaderboard(categoria="palestra")
    grade_ranking = get_grade_palestras_ranking(GRADE_PALESTRAS_EIXOS)
    inscritos = get_all_inscritos()
    recent_duels = get_recent_duels(limit=60)
    items = get_all_items(active_only=False, order_by="categoria ASC, rating_elo DESC")
    participants = get_all_participants()

    # Cursos únicos dos inscritos para o filtro
    cursos_inscritos = sorted(list({i["curso"] for i in inscritos if i.get("curso")}))
    iniciativas_inscritos = sorted(list({i["iniciativa"] for i in inscritos if i.get("iniciativa")}))

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "stats": stats,
            "leaderboard_brindes": leaderboard_brindes,
            "leaderboard_palestras": leaderboard_palestras,
            "grade_ranking": grade_ranking,
            "inscritos": inscritos,
            "cursos_inscritos": cursos_inscritos,
            "iniciativas_inscritos": iniciativas_inscritos,
            "recent_duels": recent_duels,
            "items": items,
            "participants": participants,
            "admin_username": get_admin_username(),
            "is_admin": True
        }
    )


@app.get("/ranking", response_class=HTMLResponse)
async def page_ranking(request: Request):
    """Visualização detalhada dos rankings de Brindes e Palestras com pódio (exclusivo para admin)."""
    if not is_admin_authenticated(request):
        return RedirectResponse(url=f"{BASE_PATH}/login", status_code=303)

    leaderboard_brindes = get_enriched_leaderboard(categoria="brinde")
    leaderboard_palestras = get_enriched_leaderboard(categoria="palestra")
    stats = get_stats()

    return templates.TemplateResponse(
        request=request,
        name="ranking.html",
        context={
            "leaderboard_brindes": leaderboard_brindes,
            "leaderboard_palestras": leaderboard_palestras,
            "top3_brindes": leaderboard_brindes[:3],
            "top3_palestras": leaderboard_palestras[:3],
            "stats": stats,
            "is_admin": True
        }
    )


@app.get("/api/exportar")
async def api_exportar_planilha(request: Request):
    """Gera e faz o download direto da planilha Excel (.xlsx) com múltiplas abas completas."""
    if not is_admin_authenticated(request):
        raise HTTPException(status_code=401, detail="Acesso restrito ao administrador. Faça login em /login para exportar.")

    try:
        excel_buffer = generate_excel_report()
        timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"Mercado_em_Conexao_Torneio_Elo_{timestamp_str}.xlsx"

        return StreamingResponse(
            excel_buffer,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
                "Access-Control-Expose-Headers": "Content-Disposition"
            }
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao gerar planilha Excel: {str(e)}")


@app.patch("/api/itens/{item_id}/status")
async def api_toggle_status(request: Request, item_id: str):
    """Ativa ou desativa um brinde ou tema de palestra no torneio."""
    if not is_admin_authenticated(request):
        raise HTTPException(status_code=401, detail="Não autorizado")
    novo_status = toggle_item_status(item_id)
    return {"status": "ok", "ativo": novo_status, "mensagem": "Status atualizado com sucesso!"}


@app.post("/api/admin/alterar-senha")
async def api_alterar_senha(request: Request, payload: dict):
    """Altera o login e/ou a senha de acesso administrativo."""
    if not is_admin_authenticated(request):
        raise HTTPException(status_code=401, detail="Não autorizado")

    novo_usuario = (payload.get("novo_usuario") or get_admin_username()).strip()
    nova_senha = (payload.get("nova_senha") or "").strip()

    if len(novo_usuario) < 3:
        raise HTTPException(status_code=400, detail="O login deve ter no mínimo 3 caracteres.")

    if nova_senha and len(nova_senha) < 4:
        raise HTTPException(status_code=400, detail="A senha deve ter no mínimo 4 caracteres.")

    set_admin_username(novo_usuario)
    final_pass = nova_senha if nova_senha else get_admin_password()
    if nova_senha:
        set_admin_password(nova_senha)

    token = _build_admin_token(novo_usuario, final_pass)
    response = JSONResponse({"status": "ok", "mensagem": "Credenciais administrativas atualizadas com sucesso!"})
    response.set_cookie(key=ADMIN_COOKIE_NAME, value=token, max_age=86400 * 7, httponly=True, path=BASE_PATH or "/")
    return response


@app.post("/api/admin/reset")
async def api_reset_ratings(request: Request, payload: dict):
    """Reinicia os ratings Elo e limpa duelos (com confirmação por segurança)."""
    if not is_admin_authenticated(request):
        raise HTTPException(status_code=401, detail="Não autorizado")
    senha = payload.get("confirmacao", "")
    if senha != "CONFIRMAR_RESET":
        raise HTTPException(status_code=400, detail="Confirmação de segurança incorreta.")
    reset_ratings()
    return {"status": "ok", "mensagem": "Ratings e duelos reiniciados com sucesso!"}


if __name__ == "__main__":
    print("=" * 65)
    print("🚀 Mercado em Conexão - Sistema Bradley-Terry / Elo")
    print("🌐 Formulário & Duelos dos Estudantes:  http://127.0.0.1:8000")
    print("🔒 Login do Administrador:             http://127.0.0.1:8000/login")
    print("📊 Painel de Análises & Leads:          http://127.0.0.1:8000/admin")
    print("🔑 Senha Padrão Inicial:               admin123")
    print("=" * 65)
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
