from datetime import timezone, timedelta

BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")
FINANCE = (
    ("界面新闻 · 财经", "https://plink.anyfeeder.com/jiemian/finance"),
    ("CNBC Finance", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
)
AI = (
    ("OpenAI News", "https://openai.com/news/rss.xml"),
    ("Google AI Blog", "https://blog.google/technology/ai/rss/"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
    ("Anthropic News", "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml"),
    ("量子位", "https://www.qbitai.com/feed"),
    ("极客公园", "https://www.geekpark.net/rss"),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml"),
    ("MarkTechPost", "https://www.marktechpost.com/feed/"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("Simon Willison", "https://simonwillison.net/atom/everything/"),
    ("GitHub AI & ML", "https://github.blog/ai-and-ml/feed/"),
    ("Hacker News", "https://news.ycombinator.com/rss"),
)
HARDWARE = (
    ("超能网", "https://www.expreview.com/rss.php"),
    ("快科技", "https://rss.mydrivers.com/rss.aspx?Tid=1"),
    ("TechPowerUp", "https://www.techpowerup.com/rss/news"),
    ("Tom's Hardware", "https://www.tomshardware.com/feeds/rss2/all.xml"),
)
AI_MIXED_SOURCES = frozenset({"极客公园", "Hacker News"})
HF_ORGS = ("deepseek-ai", "Qwen", "MiniMaxAI", "moonshotai", "zai-org")
AI_TERMS = (
    r"ai", r"llm", r"agent", r"gpt", r"claude", r"gemini", r"deepseek", r"qwen",
    r"minimax", r"kimi", r"openai", r"anthropic", r"deepmind", r"codex",
    r"大模型", r"模型", r"智能体", r"千问", r"智谱", r"算力", r"开源", r"推理", r"昇腾",
)
HARDWARE_TERMS = (
    r"显卡", r"显存", r"rtx\s*\d+", r"rx\s*\d+", r"arc\s*[ab]\d+", r"geforce",
    r"radeon", r"gpu", r"vram", r"内存", r"ddr[456]", r"lpddr", r"rdimm", r"udimm",
    r"dram", r"hbm", r"ssd", r"固态硬盘", r"固态", r"闪存", r"nand", r"机械硬盘",
    r"hdd", r"存储芯片", r"memory", r"storage",
)
REFERENCE_LINKS = {
    "ai": ("黑鸦Heya · AI日报合集", "https://space.bilibili.com/3706929260006322/lists/7569444?type=season"),
    "hardware": ("芝士华莱士 · 显卡日报合集", "https://space.bilibili.com/22697887/lists/2565297?type=season"),
}
IEEE = (
    ("IEEE Wireless Communications Letters", "https://ieeexplore.ieee.org/rss/TOC5962382.XML"),
    ("IEEE Transactions on Communications", "https://ieeexplore.ieee.org/rss/TOC26.XML"),
)
SATELLITE_NEWS = (
    ("3G4G Blog", "https://blog.3g4g.co.uk/feeds/posts/default"),
    ("SpaceNews", "https://spacenews.com/feed/"),
    ("SatNews", "https://news.satnews.com/feed/"),
)
NTN_TERMS = (
    "satellite communications?", "satellite networks?", "leo satellites?", "leo constellations?",
    "inter satellite", "satcom", "non ?terrestrial", "ntn", "direct to cell",
    "space to ground", "mega ?constellations?", "starlink", "cubesats?",
)
