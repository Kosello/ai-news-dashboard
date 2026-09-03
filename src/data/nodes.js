// Mock data for the AI Knowledge Space proof-of-concept.
// 20 nodes across 5 categories, hand-placed in clusters.

export const CATEGORIES = {
  models:   { label: 'Models',   color: '#a78bfa' },
  tools:    { label: 'Tools',    color: '#22d3ee' },
  research: { label: 'Research', color: '#34d399' },
  news:     { label: 'News',     color: '#fb923c' },
  social:   { label: 'Social',   color: '#f472b6' },
  spotted:  { label: 'Spotted',  color: '#fbbf24' },
}

const jitter = (c, r = 2.2) => [
  c[0] + (Math.random() - 0.5) * r,
  c[1] + (Math.random() - 0.5) * r,
  c[2] + (Math.random() - 0.5) * r,
]

const MODELS = [-7, 1, -2]
const TOOLS = [7, 0, -1]
const RESEARCH = [0, 2, -8]
const NEWS = [2, -3, 3]
const SOCIAL = [-3, -2, 6]

export const NODES = [
  // ── Models (purple) ─────────────────────────────
  {
    id: 'gpt5', category: 'models', importance: 0.98, decay: 'slow',
    title: 'GPT-5 Released', source: 'OpenAI', timeAgo: '2h ago',
    summary: 'OpenAI unveiled GPT-5 with native multimodal reasoning, a 10x cost reduction per token, and a new agentic tool-use loop. Early benchmarks show +18% over GPT-4.5 on MMLU-Pro.',
    thumbnail: 'https://picsum.photos/seed/gpt5/240/140',
    sources: [
      { name: 'OpenAI Blog', url: 'https://openai.com/blog' },
      { name: 'TechCrunch', url: 'https://techcrunch.com' },
      { name: 'arXiv', url: 'https://arxiv.org' },
      { name: 'r/LocalLLaMA', url: 'https://reddit.com/r/LocalLLaMA' },
      { name: 'Two Minute Papers', url: 'https://youtube.com' },
    ],
    position: jitter(MODELS, 1.6),
  },
  {
    id: 'llama4', category: 'models', importance: 0.9, decay: 'slow',
    title: 'Llama 4 Released', source: 'Meta AI', timeAgo: '1d ago',
    summary: 'Meta open-weights Llama 4 with a 2T-parameter MoE, 128k context, and permissive license. Runs on a single H100 with quantization.',
    thumbnail: 'https://picsum.photos/seed/llama4/240/140',
    sources: [
      { name: 'Meta AI', url: 'https://ai.meta.com' },
      { name: 'HuggingFace', url: 'https://huggingface.co' },
      { name: 'The Verge', url: 'https://theverge.com' },
    ],
    position: jitter(MODELS, 1.6),
  },
  {
    id: 'deepseekv4', category: 'models', importance: 0.93, decay: 'slow',
    title: 'DeepSeek V4 Flash', source: 'DeepSeek', timeAgo: '3d ago',
    summary: 'DeepSeek V4-Flash delivers GPT-4.5-class reasoning at 1/20th the price. Peak/off-peak pricing introduced; API now serves 3M tokens/s.',
    thumbnail: 'https://picsum.photos/seed/deepseek/240/140',
    sources: [
      { name: 'DeepSeek API', url: 'https://api.deepseek.com' },
      { name: 'r/LocalLLaMA', url: 'https://reddit.com/r/LocalLLaMA' },
      { name: 'Hacker News', url: 'https://news.ycombinator.com' },
    ],
    position: jitter(MODELS, 1.6),
  },
  {
    id: 'mistral3', category: 'models', importance: 0.8, decay: 'medium',
    title: 'Mistral Large 3', source: 'Mistral AI', timeAgo: '5d ago',
    summary: 'Mistral Large 3 focuses on code and agentic workflows, with a 256k context window and native function calling. EU-hosted.',
    thumbnail: 'https://picsum.photos/seed/mistral/240/140',
    sources: [
      { name: 'Mistral AI', url: 'https://mistral.ai' },
      { name: 'VentureBeat', url: 'https://venturebeat.com' },
    ],
    position: jitter(MODELS, 1.6),
  },
  {
    id: 'qwen3', category: 'models', importance: 0.75, decay: 'medium',
    title: 'Qwen 3 Open Weights', source: 'Alibaba', timeAgo: '1w ago',
    summary: 'Alibaba released Qwen 3 with 30B-235B sizes, Apache 2.0 license, and strong multilingual performance. Community fine-tunes exploding.',
    thumbnail: 'https://picsum.photos/seed/qwen/240/140',
    sources: [
      { name: 'Alibaba Cloud', url: 'https://alibabacloud.com' },
      { name: 'HuggingFace', url: 'https://huggingface.co' },
    ],
    position: jitter(MODELS, 1.6),
  },

  // ── Tools (cyan) ────────────────────────────────
  {
    id: 'cursor2', category: 'tools', importance: 0.88, decay: 'medium',
    title: 'Cursor 2.0', source: 'Anysphere', timeAgo: '4h ago',
    summary: 'Cursor 2.0 adds multi-agent background tasks, a new composer UI, and deep IDE integration. Now the fastest-growing dev tool.',
    thumbnail: 'https://picsum.photos/seed/cursor/240/140',
    sources: [
      { name: 'Cursor', url: 'https://cursor.com' },
      { name: 'X / Twitter', url: 'https://x.com' },
      { name: 'Hacker News', url: 'https://news.ycombinator.com' },
    ],
    position: jitter(TOOLS, 1.6),
  },
  {
    id: 'comfyui', category: 'tools', importance: 0.82, decay: 'medium',
    title: 'ComfyUI 1.0', source: 'Comfy Org', timeAgo: '1d ago',
    summary: 'ComfyUI 1.0 ships a stable API, node packaging system, and native video generation support. The local image-gen standard.',
    thumbnail: 'https://picsum.photos/seed/comfy/240/140',
    sources: [
      { name: 'Comfy Org', url: 'https://comfy.org' },
      { name: 'GitHub', url: 'https://github.com' },
    ],
    position: jitter(TOOLS, 1.6),
  },
  {
    id: 'langchain', category: 'tools', importance: 0.7, decay: 'medium',
    title: 'LangChain 1.0', source: 'LangChain', timeAgo: '2d ago',
    summary: 'LangChain 1.0 stabilizes the API, adds LangGraph Studio, and promises backward compatibility for the next 3 years.',
    thumbnail: 'https://picsum.photos/seed/langchain/240/140',
    sources: [
      { name: 'LangChain', url: 'https://langchain.com' },
      { name: 'Hacker News', url: 'https://news.ycombinator.com' },
    ],
    position: jitter(TOOLS, 1.6),
  },
  {
    id: 'v0', category: 'tools', importance: 0.78, decay: 'fast',
    title: 'v0 AI UI Builder', source: 'Vercel', timeAgo: '6h ago',
    summary: 'v0 now generates full-stack apps with database schemas and auth. Design-to-code quality keeps improving.',
    thumbnail: 'https://picsum.photos/seed/v0/240/140',
    sources: [
      { name: 'Vercel', url: 'https://v0.dev' },
      { name: 'X / Twitter', url: 'https://x.com' },
    ],
    position: jitter(TOOLS, 1.6),
  },
  {
    id: 'ollamadesk', category: 'tools', importance: 0.72, decay: 'medium',
    title: 'Ollama Desktop', source: 'Ollama', timeAgo: '3d ago',
    summary: 'Ollama Desktop brings local models to macOS/Windows with a native UI, model browser, and one-click GGUF installs.',
    thumbnail: 'https://picsum.photos/seed/ollama/240/140',
    sources: [
      { name: 'Ollama', url: 'https://ollama.com' },
      { name: 'r/LocalLLaMA', url: 'https://reddit.com/r/LocalLLaMA' },
    ],
    position: jitter(TOOLS, 1.6),
  },

  // ── Research (green) ─────────────────────────────
  {
    id: 'moe-scaling', category: 'research', importance: 0.85, decay: 'slow',
    title: 'MoE Scaling Laws', source: 'arXiv', timeAgo: '12h ago',
    summary: 'New paper derives scaling laws for mixture-of-experts models, showing optimal expert counts grow with compute budget.',
    thumbnail: 'https://picsum.photos/seed/moe/240/140',
    sources: [
      { name: 'arXiv 2508.12345', url: 'https://arxiv.org' },
      { name: 'r/MachineLearning', url: 'https://reddit.com/r/MachineLearning' },
    ],
    position: jitter(RESEARCH, 1.6),
  },
  {
    id: 'rlhf-v2', category: 'research', importance: 0.8, decay: 'slow',
    title: 'RLHF 2.0: Direct Preference Optimization', source: 'arXiv', timeAgo: '2d ago',
    summary: 'DPO variants with online sampling show 2x sample efficiency over PPO for alignment, with simpler training pipelines.',
    thumbnail: 'https://picsum.photos/seed/rlhf/240/140',
    sources: [
      { name: 'arXiv 2508.54321', url: 'https://arxiv.org' },
      { name: 'HuggingFace', url: 'https://huggingface.co' },
    ],
    position: jitter(RESEARCH, 1.6),
  },
  {
    id: 'speculative', category: 'research', importance: 0.77, decay: 'medium',
    title: 'Speculative Decoding at Scale', source: 'arXiv', timeAgo: '3d ago',
    summary: 'Google DeepMind shows 3.2x inference speedup with multi-token speculative decoding on production workloads.',
    thumbnail: 'https://picsum.photos/seed/spec/240/140',
    sources: [
      { name: 'arXiv 2508.99999', url: 'https://arxiv.org' },
      { name: 'Google DeepMind', url: 'https://deepmind.google' },
    ],
    position: jitter(RESEARCH, 1.6),
  },
  {
    id: 'world-models', category: 'research', importance: 0.9, decay: 'slow',
    title: 'World Models for Video Agents', source: 'arXiv', timeAgo: '1d ago',
    summary: 'Genie 3-style world models trained on internet video enable agents that plan in latent space. 4x better long-horizon task success.',
    thumbnail: 'https://picsum.photos/seed/world/240/140',
    sources: [
      { name: 'arXiv 2508.11111', url: 'https://arxiv.org' },
      { name: 'Two Minute Papers', url: 'https://youtube.com' },
    ],
    position: jitter(RESEARCH, 1.6),
  },

  // ── News (orange) ────────────────────────────────
  {
    id: 'openai-funding', category: 'news', importance: 0.86, decay: 'medium',
    title: 'OpenAI Raises $40B', source: 'Reuters', timeAgo: '8h ago',
    summary: 'OpenAI closes a $40B round at a $500B valuation, with commitments for new compute clusters in Texas and the EU.',
    thumbnail: 'https://picsum.photos/seed/funding/240/140',
    sources: [
      { name: 'Reuters', url: 'https://reuters.com' },
      { name: 'Bloomberg', url: 'https://bloomberg.com' },
      { name: 'TechCrunch', url: 'https://techcrunch.com' },
    ],
    position: jitter(NEWS, 1.6),
  },
  {
    id: 'eu-ai-act', category: 'news', importance: 0.83, decay: 'medium',
    title: 'EU AI Act Enforcement Begins', source: 'The Decoder', timeAgo: '1d ago',
    summary: 'First enforcement wave of the EU AI Act targets high-risk systems. Companies face fines up to 7% of global turnover.',
    thumbnail: 'https://picsum.photos/seed/euact/240/140',
    sources: [
      { name: 'The Decoder', url: 'https://the-decoder.com' },
      { name: 'Politico EU', url: 'https://politico.eu' },
    ],
    position: jitter(NEWS, 1.6),
  },
  {
    id: 'nvidia-earnings', category: 'news', importance: 0.8, decay: 'fast',
    title: 'Nvidia Earnings Beat', source: 'CNBC', timeAgo: '5h ago',
    summary: 'Nvidia beats Q2 estimates with $35B revenue, driven by AI data center demand. Guidance raised again.',
    thumbnail: 'https://picsum.photos/seed/nvidia/240/140',
    sources: [
      { name: 'CNBC', url: 'https://cnbc.com' },
      { name: 'Reuters', url: 'https://reuters.com' },
    ],
    position: jitter(NEWS, 1.6),
  },
  {
    id: 'anthropic-eu', category: 'news', importance: 0.7, decay: 'fast',
    title: 'Anthropic Opens EU HQ', source: 'FT', timeAgo: '2d ago',
    summary: 'Anthropic opens its EU headquarters in Paris, promising local data residency for Claude Enterprise customers.',
    thumbnail: 'https://picsum.photos/seed/anthropic/240/140',
    sources: [
      { name: 'Financial Times', url: 'https://ft.com' },
      { name: 'TechCrunch', url: 'https://techcrunch.com' },
    ],
    position: jitter(NEWS, 1.6),
  },

  // ── Social (pink) ────────────────────────────────
  {
    id: 'karpathy-tweet', category: 'social', importance: 0.68, decay: 'very_fast',
    title: 'Karpathy: "LLMs are becoming operating systems"', source: 'X / Twitter', timeAgo: '3h ago',
    summary: 'Andrej Karpathy\'s thread on LLM-as-OS goes viral — 40k likes, sparking debate on agentic computing.',
    thumbnail: 'https://picsum.photos/seed/karpathy/240/140',
    sources: [
      { name: 'X / Twitter', url: 'https://x.com' },
      { name: 'Hacker News', url: 'https://news.ycombinator.com' },
    ],
    position: jitter(SOCIAL, 1.6),
  },
  {
    id: 'local-llama-viral', category: 'social', importance: 0.6, decay: 'very_fast',
    title: 'r/LocalLLaMA hits 1M members', source: 'Reddit', timeAgo: '1d ago',
    summary: 'The local AI community crosses 1 million members. Top post: a 7B model running on a Raspberry Pi 5.',
    thumbnail: 'https://picsum.photos/seed/reddit/240/140',
    sources: [
      { name: 'Reddit', url: 'https://reddit.com/r/LocalLLaMA' },
    ],
    position: jitter(SOCIAL, 1.6),
  },
  {
    id: 'viral-demo', category: 'social', importance: 0.65, decay: 'very_fast',
    title: 'Real-time video gen demo blows up', source: 'X / Twitter', timeAgo: '6h ago',
    summary: 'A 30-second demo of real-time video generation from a single prompt gets 12M views in 6 hours.',
    thumbnail: 'https://picsum.photos/seed/viral/240/140',
    sources: [
      { name: 'X / Twitter', url: 'https://x.com' },
      { name: 'YouTube', url: 'https://youtube.com' },
    ],
    position: jitter(SOCIAL, 1.6),
  },
]

// Edges: [fromId, toId] — related content
export const EDGES = [
  // within models
  ['gpt5', 'llama4'], ['gpt5', 'deepseekv4'], ['llama4', 'qwen3'],
  ['deepseekv4', 'mistral3'], ['llama4', 'mistral3'],
  // within tools
  ['cursor2', 'v0'], ['cursor2', 'ollamadesk'], ['comfyui', 'ollamadesk'],
  ['langchain', 'cursor2'],
  // within research
  ['moe-scaling', 'rlhf-v2'], ['moe-scaling', 'speculative'],
  ['world-models', 'speculative'],
  // within news
  ['openai-funding', 'nvidia-earnings'], ['eu-ai-act', 'anthropic-eu'],
  // within social
  ['karpathy-tweet', 'local-llama-viral'], ['viral-demo', 'karpathy-tweet'],
  // cross-cluster
  ['gpt5', 'moe-scaling'], ['gpt5', 'openai-funding'], ['gpt5', 'karpathy-tweet'],
  ['llama4', 'local-llama-viral'], ['deepseekv4', 'speculative'],
  ['cursor2', 'karpathy-tweet'], ['world-models', 'viral-demo'],
  ['eu-ai-act', 'anthropic-eu'], ['nvidia-earnings', 'deepseekv4'],
]

// Trending topics → bubbles
export const TRENDS = [
  { id: 't1', label: 'GPT-5', nodeIds: ['gpt5', 'moe-scaling', 'openai-funding'], size: 1.6 },
  { id: 't2', label: 'Llama 4', nodeIds: ['llama4', 'local-llama-viral'], size: 1.2 },
  { id: 't3', label: 'EU AI Act', nodeIds: ['eu-ai-act', 'anthropic-eu'], size: 1.0 },
]

export const nodeById = (id) => NODES.find((n) => n.id === id)
