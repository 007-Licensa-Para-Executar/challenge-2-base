# Análise de Custo-Benefício: Arquitetura Local vs. Nuvem Auto-Hospedada (AWS/GCP) vs. APIs Externas

## 1. Resumo Executivo e Premissas do Repositório

A arquitetura atual do projeto prioriza **execução local, privacidade por design e isolamento de dados sensíveis**, combinando modelos leves locais com componentes determinísticos e artefatos treinados em CPU:

- **LLMs locais via Ollama (`http://127.0.0.1:11434` / `http://localhost:11434`):**
  - `qwen3:4b` como modelo padrão para extração (`agents/extractor/config.py`, `timeout_seconds=60`), síntese do Copilot (`agents/copilot/model.py`, `num_ctx=4096`, `num_predict=512`, `timeout=60`) e correlator (`agents/correlator/service.py`, `num_ctx=4096`, `num_predict=768`, `timeout=90`).
  - `qwen3:0.6b` como roteador leve no shell (`agents/copilot/integration_cli.py`, `SHELL_ROUTER_MODEL`, `num_ctx=2048`, `num_predict=180`, `timeout=15`), além do modo `extractive` sem chamada a LLM.
- **Embeddings densos e busca:** `intfloat/multilingual-e5-small` (`agents/copilot/tcc_rag.py`) e recuperação lexical/BM25 (`agents/copilot/retriever.py`, `chunk_chars=600`, `top_k` de `1` a `5`).
- **Classificação temática e emocional em CPU:** MLP PyTorch calibrada por temperatura (`dist/best_theme_mlp.pt`, `models/torch_mlp.py`) sobre embeddings densos `SBERTEmbedder` (`intfloat/multilingual-e5-small`, padrão `--embedder sbert` em `models/train.py`, com `ClinicalTextEmbedder` via `--embedder clinical` como alternativa leve), salvando `dist/theme_embedder.joblib`; além do classificador de emoções em NumPy puro (`models/emotion_net.py`, TF-IDF + Chi² para 7 emoções de Ekman). (Referências antigas como Macro F1 ~0,796 pertenciam a rodadas históricas pré-consolidação e não substituem métricas atuais.)
- **Transcrição de áudio e privacidade:** `Faster-Whisper` (`agents/patient_diary/transcribe.py`, `models/audio_transcribe_cli.py`), pseudonimização/cofre local (`privacy/`, `security/encryption.py`) e limite de entrada de `2.400` caracteres (`MAX_INPUT_CHARS = 2400` em `agents/extractor/contracts.py`).

> **Premissas explícitas de estimativa:**
> * **Relato médio:** ~1.200–2.400 caracteres (~300–600 tokens de entrada em PT-BR); **áudio médio:** 2 a 5 minutos por relato quando há entrada por voz.
> * **Consulta (Copilot / Correlator):** pergunta curta (~50–100 tokens) + 1 a 5 trechos recuperados (`top_k` até 5, ~300–1.500 tokens de contexto) + resposta estruturada (~180–768 tokens).
> * **Arquitetura Local:** custo marginal externo de **US$ 0** por requisição; o custo concentra-se em energia elétrica, depreciação de hardware já existente e operação local.
> * **Nuvem Auto-Hospedada (IaaS — AWS EC2 / GCP Compute Engine):** cobrança por **hora de instância ligada** (`$/hora`), armazenamento (80–100 GB SSD) e tráfego de saída; valores de referência em USD para regiões US East/Central (regiões em São Paulo `sa-east-1` / `southamerica-east1` costumam apresentar acréscimo de ~40% a 70%).
> * **APIs Externas Gerenciadas:** cobrança por **volume de tokens** (entrada + saída) e **minutos de áudio** transcritos; valores ilustrativos de referência de mercado em USD, sujeitos à tabela vigente de cada provedor.

---

## 2. Tabela Comparativa Geral (3 Cenários de Implantação)

| Dimensão | 1. Arquitetura Local Atual (On-Premise / Workstation) | 2. Nuvem Auto-Hospedada (AWS EC2 / GCP Compute Engine) | 3. APIs Externas Gerenciadas (LLM + Embeddings + STT API) |
| :--- | :--- | :--- | :--- |
| **Stack e execução** | `qwen3:4b` e `qwen3:0.6b` (Ollama), `multilingual-e5-small` / BM25, MLP CPU (`dist/best_theme_mlp.pt`), `Faster-Whisper` | Mesma stack do repositório empacotada em VM/container privado sob VPC/projeto próprio | Chamadas REST externas para chat/extração, embeddings e transcrição de áudio |
| **Dependência de rede** | Nenhuma para inferência (opera em loopback `127.0.0.1` / `localhost`) | Necessária entre cliente e servidor privado; modelos rodam internamente na VPC | Obrigatória para cada etapa de inferência; sujeita a rate limits e indisponibilidade externa |
| **Hardware necessário** | Estação local: 16 GB RAM (mín.) a 24–32 GB RAM (rec.); CPU multi-core (AVX2) ou GPU 6–8 GB VRAM | **CPU:** 8 vCPU + 32 GiB RAM (`t4g.2xlarge` / `e2-standard-8`)<br>**GPU:** 4–8 vCPU + 16–30 GiB RAM + 1× T4 (16 GB) ou 1× L4 (24 GB) | Cliente leve (2–4 GB RAM, CPU básica); processamento ocorre na infraestrutura do provedor |
| **Latência por operação** | *CPU / GPU leve:* E5-small + MLP (<50–200 ms), `extractive` (<50 ms), `qwen3:0.6b` (<1–2 s), `qwen3:4b` (~2–15 s), Whisper (0,2x–1x áudio) | *CPU VM:* ~10–18 s/op (`qwen3:4b`)<br>*GPU T4/L4 VM:* ~1,8–6 s/op (`qwen3:4b` + Whisper); `extractive`/MLP <100 ms | *API REST:* embeddings (~50–300 ms), geração LLM (~1–6 s + rede), transcrição (~2–10 s/áudio curto) |
| **Custo estimado / 1.000 relatos** | **~US$ 0 em API** (apenas energia elétrica e amortização de hardware local) | **Batch/sob demanda:** ~US$ 0,35–1,35 / 1.000 relatos<br>**24/7 fixo:** ~US$ 205/mês (CPU) a ~US$ 395–600/mês (GPU T4/L4) | *Ilustrativo (~500 tok/relato + 3 min áudio):* ~US$ 1,50–15,00 (áudio) + ~US$ 0,20–3,00 (texto/embeddings) |
| **Custo estimado / 1.000 consultas** | **~US$ 0 em API** (`extractive` e `qwen3:0.6b` têm custo energético irrisório) | **Batch/sob demanda:** <US$ 0,05 (`extractive`) a ~US$ 0,35–1,35 (`qwen3:4b`)<br>**24/7 fixo:** dilui no custo mensal da VM | *Ilustrativo (~1.500 tok entrada + ~500 tok saída):* ~US$ 0,50–8,00 / 1.000 consultas conforme tier do modelo |
| **Custo total estimado (1.000 relatos + 1.000 consultas/mês)\*** | **~US$ 0 em APIs** (custo variável marginal ~US$ 0; considera hardware local já adquirido + energia elétrica)\* | **Sob demanda / lote:** **~US$ 0,70 – US$ 2,70** + disco (~US$ 8–17/mês)<br>**Servidor ligado 24/7:** **~US$ 205 – US$ 600/mês**\* | **~US$ 2,20 – US$ 26,00/mês** (somente texto sem áudio: **~US$ 0,70 – US$ 11,00/mês**)\* |
| **Privacidade e LGPD** | **Máxima:** dados originais e tratados nunca saem da máquina local; loopback estrito | **Alta (sob controle da equipe):** dados ficam em VPC/disco criptografado próprio, mas exigem gestão de IAM, KMS, logs e escolha de região BR | **Exige governança reforçada:** envio a terceiros exige base legal, DPA/SCC, retenção zero e mitigação de transferência internacional |
| **Trade-offs de qualidade** | Modelos compactos (`4b`/`0.6b`) exigem schemas estritos e abstinência (`insufficient_evidence`), mas mantêm determinismo e controle total | Preserva exatamente o comportamento validado nos testes do repositório, com escalabilidade sob demanda | Maior fluidez e raciocínio em casos ambíguos, porém com custo variável contínuo, maior exposição regulatória e menor previsibilidade |

*\*Nota: Os valores totais são estimativas de referência e **podem sofrer variações** conforme região geográfica da nuvem (ex.: São Paulo vs. EUA), regime de contratação (On-Demand vs. Spot/Reserved), tempo de ociosidade das instâncias, proporção de relatos enviados em áudio vs. texto, tamanho médio do contexto (`top_k`), variação cambial (USD/BRL) e atualizações de tabela dos provedores.*

---

## 3. Dimensionamento de Hardware (Local e Nuvem)

| **CPU:** processador multi-core moderno (6–8+ núcleos físicos) suporta `intfloat/multilingual-e5-small` (`SBERTEmbedder`), o MLP calibrado em CPU (`best_theme_mlp.pt`), `EmotionNeuralNetwork` (NumPy), BM25 e `Faster-Whisper` em quantização `int8`.
- **RAM:**
  - **16 GB RAM (mínimo funcional):** comporta o SO, SQLite protegido e `qwen3:0.6b` ou `qwen3:4b` com `num_ctx=2048`–`4096`, exigindo cuidado para não manter Whisper e LLM carregados simultaneamente sob pressão de memória.
  - **24–32 GB RAM (recomendado em CPU):** evita paginação em disco (swap) quando embeddings/MLP, serviços de privacidade e `qwen3:4b` operam em conjunto.
- **VRAM (GPU opcional / recomendada para baixa latência):** **6–8 GB de VRAM** localmente (ou **16–24 GB VRAM** em instâncias cloud T4/L4) permite manter `qwen3:4b` e `Faster-Whisper` residentes em GPU, reduzindo a latência de geração de ~10–15 s (CPU) para ~2–4 s.

---

## 4. Detalhamento de Custos em Nuvem Auto-Hospedada (AWS e GCP)

Caso a aplicação precise ser disponibilizada remotamente para múltiplos usuários sem abrir mão do isolamento dos modelos do repositório, o custo depende do perfil da instância e do regime de funcionamento:

| Perfil de Instância | Especificação | AWS EC2 (US East, On-Demand) | GCP Compute Engine (US, On-Demand) | Throughput Estimado (`qwen3:4b`) | Custo / 1.000 Ops (Uso Sob Demanda) | Custo Total Estimado (2.000 ops/mês: sob demanda vs. 24/7)\* |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CPU Dedicada** | 8 vCPUs, 32 GiB RAM, 80 GB SSD | `t4g.2xlarge`: **~US$ 0,269/h** (~US$ 205/mês 24/7 com disco) | `e2-standard-8` / `n2-standard-8`: **~US$ 0,27–0,39/h** (~US$ 205–295/mês 24/7) | ~200–350 ops/h (~10–18 s/op) | **~US$ 0,77 – US$ 1,35** | **Sob demanda:** ~US$ 10–15/mês (com disco)<br>**24/7:** ~US$ 205–295/mês\* |
| **GPU Entrada (T4 16 GB)** | 4–8 vCPUs, 16–30 GiB RAM, 1× T4, 100 GB SSD | `g4dn.xlarge`: **~US$ 0,526/h** (~US$ 395/mês 24/7; SP ~US$ 0,894/h) | `n1-standard-8` + 1× T4: **~US$ 0,73–0,95/h** (Spot ~US$ 0,41/h) | ~600–1.000 ops/h (~3,5–6 s/op) | **~US$ 0,53 – US$ 1,20** | **Sob demanda:** ~US$ 12–18/mês (com disco)<br>**24/7:** ~US$ 395–545/mês\* |
| **GPU L4 (24 GB)** | 4 vCPUs, 16 GiB RAM, 1× L4, 100 GB SSD | `g6.xlarge`: **~US$ 0,805/h** (~US$ 600/mês 24/7) | `g2-standard-4`: **~US$ 0,707/h** (~US$ 525/mês 24/7; Spot ~US$ 0,423/h) | ~1.200–2.000 ops/h (~1,8–3 s/op) | **~US$ 0,35 – US$ 0,67** | **Sob demanda:** ~US$ 12–18/mês (com disco)<br>**24/7:** ~US$ 525–600/mês\* |
| **Nó Leve (Sem LLM)** | 2–4 vCPUs, 8–16 GiB RAM, 50 GB SSD | `t4g.large`: **~US$ 0,067/h** (~US$ 55/mês 24/7) | `e2-standard-2`: **~US$ 0,067/h** (~US$ 55/mês 24/7) | >5.000 consultas/h (`extractive` + MLP CPU) | **< US$ 0,05** | **24/7:** **~US$ 55/mês** (inclui disco)\* |

*\*Nota: Os totais mensais incluem estimativa de disco persistente (EBS/Persistent Disk), mas **podem sofrer variações** conforme região (ex.: Brasil vs. EUA), tráfego de saída (egress), uso de instâncias Spot/Preemptible e tempo efetivo em que a VM permanece ligada.*

---

## 5. Latência por Operação e Gargalos Práticos

1. **Ingestão e pseudonimização (`privacy/` / `security/`):** milissegundos a poucas centenas de milissegundos para textos até `2.400` caracteres (`MAX_INPUT_CHARS`).
2. **Transcrição de áudio (`Faster-Whisper`):** proporcional à duração do áudio e ao hardware; é o principal gargalo em relatos por voz quando executado em CPU pura.
3. **Classificação temática (`SBERTEmbedder` / `ClinicalTextEmbedder` + MLP em CPU):** execução sub-segundo por relato após carregamento do encoder, adequada para triagem síncrona.
4. **Extração (Agente 1) e síntese (Agente 2) com `qwen3:4b`:** concentram o maior tempo computacional (`num_ctx=4096`, `num_predict` de `512` a `768`, timeouts de `60s`–`90s`).
5. **Recuperação (`BM25` / `multilingual-e5-small` + `extractive`):** resposta em milissegundos para `top_k` de `1` a `5`, servindo como alternativa imediata e determinística sem depender da geração por LLM.

---

## 6. Privacidade (LGPD) e Trade-offs de Qualidade

### Benefícios sob a ótica da LGPD
Relatos de diário envolvem dados pessoais e potencialmente **dados pessoais sensíveis** ligados à saúde e ao estado emocional (Art. 5º, II e Art. 11 da LGPD, além das medidas técnicas de segurança do Art. 46):
- **Arquitetura Local:** oferece o maior nível de proteção e simplicidade regulatória, pois o texto original e as evidências permanecem isolados na máquina local sob loopback (`127.0.0.1` / `localhost`) após pseudonimização prévia.
- **Nuvem Auto-Hospedada (AWS/GCP):** mantém os dados sob controle exclusivo da organização (sem compartilhamento com modelos de terceiros), mas exige configurar criptografia em repouso/trânsito, controle de acesso estrito e hospedagem preferencialmente em região brasileira (`sa-east-1` / `southamerica-east1`) para evitar transferência internacional de dados.
- **APIs Externas:** elevam a superfície de risco e a complexidade jurídica (DPA, cláusulas de não retenção/não treinamento e transferência internacional).

### Trade-offs de qualidade
- **Modelos locais compactos (`qwen3:4b` / `qwen3:0.6b` + MLP):** entregam previsibilidade e custo marginal nulo, mitigando limitações de raciocínio complexo por meio de **schemas Pydantic estritos, verificação exata de citações/offsets, bloqueio de afirmações clínicas proibidas e abstinência (`insufficient_evidence`)**.
- **APIs externas:** oferecem maior fluidez textual e capacidade em casos abertos, mas a um custo recorrente que cresce linearmente com o volume e com maior exigência de conformidade.

---

## 7. Recomendação Fundamentada no Repositório

1. **Cenário padrão (uso local / piloto / baixo a médio volume):** **manter a arquitetura local atual** (`Ollama qwen3:4b / 0.6b`, `intfloat/multilingual-e5-small` / BM25, MLP em CPU e `Faster-Whisper`), priorizando o modo **`extractive`** e o roteador **`qwen3:0.6b`** para consultas simples, reduzindo latência e consumo de CPU sem custo externo.
2. **Cenário multiusuário remoto com isolamento de dados (AWS/GCP):** adotar **topologia híbrida sob demanda** — manter um nó leve de CPU (~US$ 55/mês) para armazenamento protegido, pseudonimização, MLP CPU e modo `extractive`, ativando instâncias com GPU de entrada (`g4dn.xlarge` na AWS ou `g2-standard-4` / Spot na GCP) apenas sob demanda ou em lotes assíncronos de transcrição e extração com `qwen3:4b` (evitando pagar US$ 395–600/mês por uma GPU ociosa 24/7).
3. **APIs externas gerenciadas:** restringir a benchmarks controlados com dados sintéticos ou contingência devidamente contratada sob rigorosa adequação à LGPD e sem envio de dados originais não tratados.