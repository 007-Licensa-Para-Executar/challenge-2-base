"""Gera evaluation/emotion_holdout_v2.json (relatos fictícios; sem treino)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "evaluation" / "emotion_holdout_v2.json"
SHORT = 120

# (id, text, labels, ambiguity, rationale)
# labels: lista Ekman; ambiguity: clear|ambiguous|abstain
RAW: list[tuple[str, str, list[str], str, str]] = [
    ("eh_001", "Recebi uma notícia maravilhosa e fiquei muito feliz.", ["alegria"], "clear", "feliz/maravilhosa"),
    ("eh_002", "Senti gratidão genuína pelo apoio da equipe hoje.", ["alegria"], "clear", "gratidão"),
    ("eh_003", "Estou radiante com a aprovação inesperada do projeto.", ["alegria"], "clear", "radiante/aprovação"),
    ("eh_004", "O alívio depois do resultado positivo me deixou leve.", ["alegria"], "clear", "alívio positivo"),
    ("eh_005", "Estou triste desde que perdi uma pessoa querida.", ["tristeza"], "clear", "triste/perdi"),
    ("eh_006", "Chorei sozinho no banheiro sem conseguir explicar.", ["tristeza"], "clear", "chorei"),
    ("eh_007", "Um vazio pesado ficou depois da despedida definitiva.", ["tristeza"], "clear", "vazio/despedida"),
    ("eh_008", "A saudade dolorosa voltou sem aviso no fim da tarde.", ["tristeza"], "clear", "saudade dolorosa"),
    ("eh_009", "Estou com medo de não conseguir pagar minhas contas.", ["medo"], "clear", "medo/contas"),
    ("eh_010", "A ansiedade da entrevista me deixou com o coração disparado.", ["medo"], "clear", "ansiedade/disparado"),
    ("eh_011", "Fiquei apavorado com a possibilidade de demissão.", ["medo"], "clear", "apavorado/demissão"),
    ("eh_012", "Tenho pânico só de pensar no resultado do exame.", ["medo"], "clear", "pânico/exame"),
    ("eh_013", "Fiquei com muita raiva depois de uma discussão injusta.", ["raiva"], "clear", "raiva/injusta"),
    ("eh_014", "A indignação com o descaso me deixou irritado o dia todo.", ["raiva"], "clear", "indignação/irritado"),
    ("eh_015", "Quis explodir quando ouvi o desrespeito na reunião.", ["raiva"], "clear", "explodir/desrespeito"),
    ("eh_016", "Senti ódio momentâneo pela humilhação pública.", ["raiva"], "clear", "ódio/humilhação"),
    ("eh_017", "Senti muita repulsa ao encontrar comida estragada.", ["nojo"], "clear", "repulsa/estragada"),
    ("eh_018", "O cheiro podre me deu náusea imediata.", ["nojo"], "clear", "podre/náusea"),
    ("eh_019", "Aquela hipocrisia me causou asco moral.", ["nojo"], "clear", "asco/hipocrisia"),
    ("eh_020", "Fiquei enjoado só de lembrar da sujeira do local.", ["nojo"], "clear", "enjoado/sujeira"),
    ("eh_021", "Fui surpreendido por uma visita que não esperava.", ["surpresa"], "clear", "surpreendido"),
    ("eh_022", "Fiquei espantado com a revelação inesperada.", ["surpresa"], "clear", "espantado"),
    ("eh_023", "A notícia chegou de súbito e me deixou sem palavras.", ["surpresa"], "clear", "de súbito"),
    ("eh_024", "Que choque descobrir o resultado antes do anúncio oficial.", ["surpresa"], "clear", "choque"),
    ("eh_025", "Hoje organizei meus arquivos e arrumei minha mesa.", ["neutro"], "clear", "rotina factual"),
    ("eh_026", "Limpei a estante, dobrei roupas e guardei livros no armário.", ["neutro"], "clear", "tarefas domésticas"),
    ("eh_027", "Comprei pão, voltei pela calçada e anotei a lista do mercado.", ["neutro"], "clear", "compras rotina"),
    ("eh_028", "Imprimi o cronograma, grampiei as folhas e arquivei a pasta.", ["neutro"], "clear", "organização"),
    ("eh_029", "Reguei as plantas, abri a janela e limpei o parapeito.", ["neutro"], "clear", "manutenção casa"),
    ("eh_030", "Assisti a um episódio curto sobre jardinagem na televisão.", ["neutro"], "clear", "atividade neutra"),
    ("eh_031", "Passei a tarde reorganizando a despensa e rotulando potes sem pressa nem emoção especial.", ["neutro"], "clear", "neutro longo"),
    ("eh_032", "Fui à papelaria, comprei canetas e voltei alinhando a escrivaninha para a semana.", ["neutro"], "clear", "neutro longo"),
    ("eh_033", "Estou dormindo mal e tenho dores de cabeça.", ["neutro"], "ambiguous", "sintoma físico sem afeto explícito; aceitável neutro"),
    ("eh_034", "Acordei com a nuca travada e o estômago embrulhado após poucas horas de sono.", ["neutro"], "ambiguous", "físico; sem emoção nomeada"),
    ("eh_035", "Estou preocupado com as cobranças no trabalho e minhas metas.", ["medo"], "clear", "preocupado/cobranças≈medo/ansiedade"),
    ("eh_036", "O prazo da entrega e a fila de e-mails me deixaram em alerta constante.", ["medo"], "clear", "alerta/prazo"),
    ("eh_037", "Errei um cálculo na frente da equipe e saí com medo do próximo checkpoint.", ["medo"], "clear", "medo laboral"),
    ("eh_038", "A surpresa do bônus me deixou alegre de verdade.", ["surpresa", "alegria"], "clear", "multi explícita"),
    ("eh_039", "Fiquei feliz com o elogio, mas ainda com medo da apresentação.", ["alegria", "medo"], "clear", "multi"),
    ("eh_040", "A brincadeira cruel me pegou de surpresa e me deixou com raiva.", ["surpresa", "raiva"], "clear", "multi"),
    ("eh_041", "Chorei de alívio quando a dívida foi renegociada.", ["tristeza", "alegria"], "ambiguous", "choro+alívio; aceitável tristeza|alegria|multi"),
    ("eh_042", "Hoje foi um dia estranho, não sei exatamente como me senti.", ["neutro"], "abstain", "ambíguo; abstenção aceitável"),
    ("eh_043", "Algo mudou no ar depois da conversa, mas não sei nomear.", ["neutro"], "abstain", "sem evidência emocional clara"),
    ("eh_044", "A visita inesperada foi só isso: inesperada, sem gosto bom nem ruim.", ["surpresa"], "ambiguous", "surpresa sem valência"),
    ("eh_045", "Recebi uma promoção surpresa e comemorei com a família inteira.", ["surpresa", "alegria"], "clear", "surpresa positiva"),
    ("eh_046", "A demissão chegou sem aviso e me deixou em choque e tristeza.", ["surpresa", "tristeza"], "clear", "surpresa negativa"),
    ("eh_047", "O cheiro do hospital me deu um desconforto estranho, quase enjoo.", ["nojo"], "ambiguous", "desconforto≈nojo sutil"),
    ("eh_048", "Revirei a gaveta, separei cabos e joguei fora o que estava quebrado.", ["neutro"], "clear", "neutro curto"),
    ("eh_049", "Li duas páginas do jornal no ponto e segui para o trabalho.", ["neutro"], "clear", "neutro curto"),
    ("eh_050", "Troquei a capa do sofá e sacudi as almofadas da sala.", ["neutro"], "clear", "neutro curto"),
    ("eh_051", "A cobrança do chefe me irritou e me deixou com medo de errar de novo.", ["raiva", "medo"], "clear", "multi laboral"),
    ("eh_052", "Senti um aperto no peito de tristeza ao ver a casa vazia depois do luto.", ["tristeza"], "clear", "luto"),
    ("eh_053", "Fiquei furioso com a injustiça e precisei sair da sala.", ["raiva"], "clear", "fúria/injustiça"),
    ("eh_054", "O susto do barulho alto passou rápido, sem outras emoções claras.", ["surpresa"], "ambiguous", "susto≈surpresa"),
    ("eh_055", "Estou otimista com o tratamento e grato pela equipe de saúde.", ["alegria"], "clear", "otimismo/gratidão"),
    ("eh_056", "A vergonha depois do erro público me deixou querendo desaparecer.", ["tristeza", "medo"], "ambiguous", "vergonha→tristeza/medo"),
    ("eh_057", "No mercado escolhi frutas, pão e detergente e voltei andando sem pressa.", ["neutro"], "clear", "neutro longo compras"),
    ("eh_058", "Lavei a bicicleta, conferi os pneus e guardei o capacete no gancho.", ["neutro"], "clear", "neutro longo"),
    ("eh_059", "A fila de exames me deixou nervosa e com medo do diagnóstico.", ["medo"], "clear", "medo saúde"),
    ("eh_060", "Que nojo daquela atitude falsa na confraternização.", ["nojo"], "clear", "nojo moral"),
    ("eh_061", "Não sinto nada em especial; só cumpri a rotina combinada.", ["neutro"], "clear", "declaração de ausência afetiva"),
    ("eh_062", "A mensagem seca do parceiro me deixou triste e irritado ao mesmo tempo.", ["tristeza", "raiva"], "clear", "multi vínculo"),
    ("eh_063", "Descobri de repente que haviam cancelado o evento sem aviso.", ["surpresa"], "clear", "cancelamento súbito"),
    ("eh_064", "A dor lombar atrapalhou a manhã; apenas relatei o sintoma no caderno.", ["neutro"], "ambiguous", "físico sem emoção"),
    ("eh_065", "Estou exausto e sem ânimo desde que a meta dobrou sem recursos.", ["tristeza"], "ambiguous", "desânimo laboral"),
    ("eh_066", "Uma visita surpresa da prima me alegrou depois de meses sem encontro.", ["surpresa", "alegria"], "clear", "surpresa positiva"),
    ("eh_067", "O silêncio depois da discussão pesou mais que a própria briga.", ["tristeza", "raiva"], "ambiguous", "vínculo ambíguo"),
    ("eh_068", "Organizei as canetas por cor e limpei o teclado com álcool.", ["neutro"], "clear", "neutro curto"),
    ("eh_069", "Fiquei em pânico no elevador lotado e precisei descer no andar seguinte.", ["medo"], "clear", "pânico situacional"),
    ("eh_070", "A comida azeda me fez recuar com asco na primeira garfada.", ["nojo"], "clear", "asco alimentar"),
    ("eh_071", "Talvez esteja bem, talvez não; hoje não consigo classificar.", ["neutro"], "abstain", "abstenção explícita"),
    ("eh_072", "A notícia da transferência me pegou de surpresa e sem valência clara ainda.", ["surpresa"], "ambiguous", "surpresa sem polaridade"),
]


def build() -> list[dict]:
    rows = []
    for eid, text, labels, ambiguity, rationale in RAW:
        rows.append(
            {
                "id": eid,
                "text": text,
                "labels": labels,
                "acceptable_labels": labels if ambiguity != "abstain" else labels + ["abstain"],
                "ambiguity": ambiguity,
                "neutral": labels == ["neutro"],
                "char_count": len(text),
                "length_bin": "short" if len(text) < SHORT else "long",
                "rationale": rationale,
                "source": "synthetic_fictional_holdout_v2",
                "selection_forbidden": True,
            }
        )
    return rows


def main() -> None:
    rows = build()
    assert 60 <= len(rows) <= 100, len(rows)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} holdout rows -> {OUT}")


if __name__ == "__main__":
    main()
