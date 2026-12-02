"""Closed catalog of text fixtures allowed by the local synthetic demo."""

CLARA_DEMO_ENTRY_TEXTS = {
    f"10000001-0000-4000-8000-{index:012d}": text
    for index, text in enumerate(
        (
            "Fiquei até tarde revisando planilhas por cobrança de metas da chefia. Senti um cansaço extremo e falta de energia ao fechar o notebook.",
            "Hoje recebi elogio da coordenadora pelo novo fluxo do projeto e consegui organizar minha semana sem pânico.",
            "Acordei às 3h da manhã com taquicardia e não consegui voltar a dormir pensando nos prazos.",
            "Caminhei 30 minutos no parque de manhã e tomei sol, meu corpo ficou mais leve o dia inteiro.",
            "Almocei com minha irmã e conversamos sem pressa; me senti acolhida e compreendida por ela.",
            "Tive uma discussão tensa em casa sobre divisão de tarefas e acabei me fechando no quarto.",
            "Senti muita saudade do meu avô ao ver fotos antigas; chorei bastante, mas com carinho nas lembranças.",
            "Sinto medo de me expor no relacionamento e repetir padrões antigos de silêncio quando fico magoada.",
            "Conseguimos conversar com calma no jantar sobre limites e me senti mais segura na relação.",
            "Fiquei travada olhando o artigo da pós-graduação e senti culpa por não render o quanto eu queria.",
            "Quitei a fatura atrasada do cartão e montei uma planilha simples; tirou um peso dos ombros.",
            "Me comparei muito com colegas na rede social e me achei insuficiente no meu próprio ritmo.",
            "Consegui dizer não a um pedido extra sem pedir desculpas exageradas e respeitei meu descanso.",
        ),
        start=1,
    )
}

SYNTHETIC_FIXTURES = frozenset(
    {
        "Relato fictício sobre sono curto.",
        "jardim antigo alfa",
        "jardim novo beta",
    }
    | frozenset(CLARA_DEMO_ENTRY_TEXTS.values())
)

CLARA_DEMO_ENTRY_IDS = frozenset(CLARA_DEMO_ENTRY_TEXTS)
