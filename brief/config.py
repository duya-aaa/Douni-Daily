from datetime import timezone, timedelta

BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")
FINANCE = (
    ("界面新闻 · 财经", "https://plink.anyfeeder.com/jiemian/finance"),
    ("CNBC Finance", "https://www.cnbc.com/id/10000664/device/rss/rss.html"),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
)
AI = (
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml"),
    ("Hacker News", "https://news.ycombinator.com/rss"),
    ("GitHub AI & ML", "https://github.blog/ai-and-ml/feed/"),
)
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
