"""When a chat turn goes online, and with which words (user request of 2026-12-24).

Only for things that change by the day (weather, news, prices, results) or when
he asks for a search in so many words.  The query is put together here, by
program: his name, contacts, address and what he said about himself stay out.
"""
import datetime
import re

_S = r'[^。！？!?\n]'
_CITIES = (
    '北京 上海 天津 重庆 香港 澳门 台北 高雄 台中 台南 石家庄 唐山 秦皇岛 邯郸 邢台 保定 张家口 承德 沧州 廊坊 衡水 雄安 太原 大同 阳泉 长治 晋城 朔州 晋中 运城 忻州 临汾 吕梁 '
    '呼和浩特 包头 乌海 赤峰 通辽 鄂尔多斯 呼伦贝尔 巴彦淖尔 乌兰察布 锡林郭勒 阿拉善 沈阳 大连 鞍山 抚顺 本溪 丹东 锦州 营口 阜新 辽阳 盘锦 铁岭 朝阳市 葫芦岛 长春 吉林市 四平 辽源 通化 白山市 松原 白城 延边 延吉 '
    '哈尔滨 齐齐哈尔 鸡西 鹤岗 双鸭山 大庆 伊春 佳木斯 七台河 牡丹江 黑河 绥化 漠河 南京 无锡 徐州 常州 苏州 南通 连云港 淮安 盐城 扬州 镇江 泰州 宿迁 昆山 江阴 张家港 常熟 '
    '杭州 宁波 温州 嘉兴 湖州 绍兴 金华 衢州 舟山 台州 丽水 义乌 合肥 芜湖 蚌埠 淮南 马鞍山 淮北 铜陵 安庆 黄山 滁州 阜阳 宿州 六安 亳州 池州 宣城 福州 厦门 莆田 三明 泉州 漳州 南平 龙岩 宁德 '
    '南昌 景德镇 萍乡 九江 新余 鹰潭 赣州 吉安 宜春 抚州 上饶 济南 青岛 淄博 枣庄 东营 烟台 潍坊 济宁 泰安 威海 日照 临沂 德州 聊城 滨州 菏泽 郑州 开封 洛阳 平顶山 安阳 鹤壁 新乡 焦作 濮阳 许昌 漯河 三门峡 南阳 商丘 信阳 周口 驻马店 济源 '
    '武汉 黄石 十堰 宜昌 襄阳 鄂州 荆门 孝感 荆州 黄冈 咸宁 随州 恩施 长沙 株洲 湘潭 衡阳 邵阳 岳阳 常德 张家界 益阳 郴州 永州 怀化 娄底 湘西 广州 韶关 深圳 珠海 汕头 佛山 江门 湛江 茂名 肇庆 惠州 梅州 汕尾 河源 阳江 清远 东莞 中山 潮州 揭阳 云浮 '
    '南宁 柳州 桂林 梧州 北海 防城港 钦州 贵港 玉林 百色 贺州 河池 来宾 崇左 海口 三亚 三沙 儋州 成都 自贡 攀枝花 泸州 德阳 绵阳 广元 遂宁 内江 乐山 南充 眉山 宜宾 广安 达州 雅安 巴中 资阳 阿坝 甘孜 凉山 西昌 九寨沟 贵阳 六盘水 遵义 安顺 毕节 铜仁 黔东南 黔南 '
    '昆明 曲靖 玉溪 保山 昭通 丽江 普洱 临沧 楚雄 红河 文山 西双版纳 大理 德宏 香格里拉 拉萨 日喀则 昌都 林芝 山南 那曲 西安 铜川 宝鸡 咸阳 渭南 延安 汉中 榆林 安康 商洛 兰州 嘉峪关 金昌 白银市 天水 武威 张掖 平凉 酒泉 庆阳 定西 陇南 敦煌 '
    '西宁 海东 格尔木 银川 石嘴山 吴忠 固原 中卫 乌鲁木齐 克拉玛依 吐鲁番 哈密 昌吉 伊犁 伊宁 喀什 和田 阿克苏 石河子 库尔勒 阿勒泰 '
    '东京 大阪 京都 札幌 首尔 釜山 新加坡 曼谷 清迈 普吉 吉隆坡 雅加达 巴厘岛 河内 胡志明 马尼拉 新德里 孟买 迪拜 伊斯坦布尔 莫斯科 伦敦 巴黎 柏林 慕尼黑 法兰克福 罗马 米兰 威尼斯 马德里 巴塞罗那 阿姆斯特丹 布鲁塞尔 维也纳 苏黎世 日内瓦 布拉格 '
    '斯德哥尔摩 哥本哈根 赫尔辛基 奥斯陆 雷克雅未克 纽约 洛杉矶 旧金山 西雅图 芝加哥 波士顿 华盛顿 拉斯维加斯 多伦多 温哥华 蒙特利尔 悉尼 墨尔本 奥克兰 开罗').split()
_CITY_RE = re.compile('|'.join(sorted(_CITIES, key=len, reverse=True)))
_AREA_RE = re.compile(r'[\u4e00-\u9fff]{2,4}?(?:市|县|区|州|旗|镇|岛|山)(?![上里顶下])')
_NOT_AREA = re.compile(r'小区|地区|城市|哪|这|那|景区|山区|市区|郊区|社区|我们|今天|明天|后天|超市|爬|登|去|在')

# --- 天气 ---------------------------------------------------------------------
_SKY = r'(?:天气|气温|温度|空气质量|pm2\.?5|雾霾|台风|紫外线|湿度)'
_DAY = r'(?:今[天日晚早]|明[天日晚早]|后天|大后天|昨天|现在|此刻|这会儿|外面|外头|这两天|这几天|最近|周末|(?:这|本|下)?(?:周|星期|礼拜)[一二三四五六日天末]|早上|上午|中午|下午|晚上|夜里|待会儿?|等会儿?|未来|接下来|\d{1,2}[号日])'
_ASK = r'(?:怎么样|怎样|如何|咋样|好不好|好吗|多少|几度|吗|么|呢|不会|会不会|有没有|要不要|高不高|低不低|严不严重|[?？]|什么样|啥样)'
_WEATHER_RES = (
    re.compile(_SKY + _S + r'{0,14}' + _ASK, re.I),
    re.compile(r'(?:查|看|报|搜|问|说|告诉我|播)(?:一?下|看|查)?' + _S + r'{0,14}' + _SKY, re.I),
    re.compile(_DAY + _S + r'{0,12}(?:(?:会不会|会|要|有没有|有|还)?(?:下|刮|降|起|升|回)(?:大|小|暴)?(?:雨|雪|风|雾|温|霜|冰雹)|冷|热|晴|阴)[^，,。！？!?\n]{0,6}(?:吗|么|[?？]|呢|(?:不|没|没有)(?=[啊呀呢，,。！？!?\s]*$))'),
    re.compile(r'(?:下不下|刮不刮|降不降)(?:大|小|暴)?(?:雨|雪|风|温|雾)|有雨吗|有雪吗'),
    re.compile(r'(?:' + _DAY + r'|外面)[^，,。！？!?\n]{0,6}([冷热晴潮闷])不\1'),
    re.compile(_DAY + r'[^，,。！？!?\n]{0,6}空气[^，,。！？!?\n]{0,4}(?:怎么样|怎样|如何|咋样|好不好|好吗|差不差|差吗)'),
    re.compile(_DAY + r'[^，,。！？!?\n]{0,6}(?:几点|什么时候)(?:日出|日落|天亮|天黑)'),
    re.compile(r'(?:会不会|要不要|有没有|是不是)(?:又|还|要|在)?(?:下|刮|降)(?:大|小|暴)?(?:雨|雪|温|风)'),
    re.compile(_DAY + _S + r'{0,8}(?:多少|几)度(?!数)'),
    re.compile(_DAY + _S + r'{0,8}(?:要|用|需要|得)不?(?:要|用|需要)?(?:带|拿)伞'),
    re.compile(r'(?:外面|外头|今天|明天)' + _S + r'{0,3}(?:冷不冷|热不热)'),
    # 「要不要带伞」「出门要带伞吗」, 「这两天要穿秋裤吗」, 「早晚温差大吗」
    re.compile(r'^(?:(?:那|我|出门|出去|上班|上学|等下)[，,\s]*)*(?:(?:需?要不要|用不用|需不需要|该不该)(?:带|拿)(?:把|上)?伞|(?:需要|要|用|得|该)(?:带|拿)(?:把|上)?伞(?:吗|么|不|[?？]))'),
    re.compile(_DAY + r'(?!' + _S + r'{0,10}[你她他])' + _S + r'{0,8}(?:要|用|需要|得|能|可以|该)不?(?:要|用|能|可以|该)?穿' + _S + r'{0,3}(?:羽绒服|外套|大衣|棉袄|棉衣|毛衣|秋裤|短袖|短裤|厚|薄)' + _S + r'{0,4}(?:吗|么|[?？])'),
    re.compile(r'(?:^(?:早晚|昼夜)|' + _DAY + r')' + _S + r'{0,4}温差' + _S + r'{0,4}(?:大不大|大吗|多少|高吗|[?？])'),
    re.compile(r'(?:' + _DAY + r')[^，,。！？!?\n]{0,8}(?:会不会|有没有|是不是|要不要|会|有|来|刮|起|打)[^，,。！？!?\n]{0,6}(?:台风|沙尘暴?|雷阵雨|雷暴|打雷|冰雹|寒潮|大雾|雾霾|高温|结冰|降温|变天|转晴|放晴|回暖)[^，,。！？!?\n]{0,4}(?:$|[?？])'),
    re.compile(r'^(?:' + _DAY + r'|的|\s)*(?:[\u4e00-\u9fff]{2,5})?(?:' + _DAY + r'|的|\s)*(?:天气|气温)(?:预报)?[?？。]?$'),
)
_NOT_WEATHER_RE = re.compile(
    r'心情|心里|感觉像|好像|就像|像是?下|如果|要是|假如|喜欢|讨厌|为什么|为何|为啥|怎么(?:形成|产生|来的|做出|预报|测|算)|原理|是什么意思|小说|歌|诗|电影|游戏|写|翻译|'
    r'水温|体温|室温|油温|烤箱|显卡|cpu|gpu|电脑|空调|冰箱|培养|煮|泡|洗|烤|水的|锅|星球|仙舟|空间站|罗浮|匹诺康尼|雅利洛|翁法罗斯|贝洛伯格|这种天气|(?:天气|天)(?:真|好|太|这么|那么)(?:好|冷|热|差|棒)?(?!不)', re.I)
_HERS_RE = re.compile(r'(?:你|您)(?:那边|那里|那儿|们那|现在在|住的|在的)')

# --- 新闻、价格、赛果 ------------------------------------------------------------
_NEWS_RES = (
    re.compile(r'(?:今天|今日|最近|这两天|这几天|最新|昨天|现在|近期)的?' + _S + r'{0,14}(?:新闻|头条|热搜|热点|时事)'),
    re.compile(r'(?:有(?:什么|啥|哪些|没有)|看看?|说说|讲讲|播|念|查)' + _S + r'{0,8}(?:新闻|头条|热搜)'),
    re.compile(r'(?:新闻|热搜|头条)(?:上)?(?:有(?:什么|啥)|是什么|第一)'),
    re.compile(r'(?:最新(?:的)?(?:消息|进展|情况|动态|版本|政策|公告)|有(?:什么|啥)新(?:消息|进展))'),
)
# 「你平时看新闻吗」 is about her; 「你能看看今天的新闻吗」 names a day.
_HER_HABIT_RE = re.compile(r'(?:你|您)(?:平时|平常|一般|通常|有时候?|也|会|都|还|常常?|经常|最?爱|最?喜欢|喜不喜欢|自己|会不会|对|[，,\s])*(?:看|关注|关心|听|刷|炒|买|懂|了解|感兴趣)(?!看|一下|查)[^。！？!?\n]{0,8}(?:吗|么|不|呢|感兴趣|[?？])')
_INTEREST_RE = re.compile(r'(?:你|您)(?:也|还)?对[^，。！？!?\n]{1,8}(?:有(?:没有)?|没)?(?:兴趣|感兴趣|关注)')
_NOW_RE = re.compile(_DAY + r'|最新|昨天|目前')
_NOT_NEWS_RE = re.compile(r'喜欢看|爱看|不看|新闻(?:学|专业|系|稿|写作|联播的)|写(?:一?[篇条个])|(?:你|我|咱|他|她|家里)(?:们)?(?:的|这边|那边|最近)?(?:有什么|有啥)?(?:的)?(?:最新|新)(?:的)?(?:消息|进展|情况|动态)')
_GOODS = r'(?:黄金(?!分割|比例|时代|时期|时段|周|档|搭档|矿|年代|圣)|白银(?!市)|铂金|原油|限行|金价|银价|油价|汽油|柴油|房价|股价|股票|股市|大盘|上证|深证|恒生|纳斯达克|道琼斯|基金净值|汇率|比特币|以太坊|票价|机票|车票|火车票|高铁票|门票|猪肉价|菜价|电价|行情)'
_PRICE_RES = (
    re.compile(_GOODS + _S + r'{0,10}(?:多少|尾号|怎么样|如何|咋样|涨|跌|几块|几毛|贵不贵|还有吗|有没有|[?？]|吗)'),
    re.compile(r'(?:今天|现在|目前|最新|当前|查一?下|昨天)的?' + _S + r'{0,8}' + _GOODS),
    re.compile(r'(?:美元|欧元|日元|英镑|港币|韩元|卢布|澳元)' + _S + r'{0,8}(?:人民币|汇率|多少)'),
    re.compile(r'(?:现在|目前|今天|最新|最近|官网|市场价)' + _S + r'{0,16}(?:多少钱|什么价|卖多少|几块钱|价格|报价)'),
    re.compile(r'[A-Za-z][A-Za-z0-9 ]{2,}[^。！？!?\n]{0,8}(?:多少钱|什么价|价格)'),
)
_NOT_PRICE_RE = re.compile(r'(?:我|咱们?)(?:一共|总共|今天|这个月|现在)*(?:花|欠|赚|存|剩|有|带)|(?:你|您)(?:的|这件|身上|那|现在(?:有|身))|为什么|原理|是什么意思|怎么(?:算|炒|投资|看懂)|信用点|星琼|怎么形成|小时候|以前|当年|古代')
_SCORE_RES = (
    re.compile(r'(?:昨[天晚]|今[天晚]|刚刚|刚才|现在|上一场|这场)' + _S + r'{0,14}(?:比分|谁赢|赢了吗|输了吗|几比几|比赛结果|战况)'),
    # 「赢了没」「输没输」, about a match and not about him or her.
    re.compile(r'^(?!.{0,12}[你您我咱])' + _S + r'{0,16}(?:昨[天晚]|今[天晚早]|刚刚|刚才|前天|上一场|这场|周[一二三四五六日末]|球|队|比赛|决赛|联赛|世界杯|欧冠|英超|西甲|中超|国足|女排|女足|[Nn][Bb][Aa]|[Cc][Bb][Aa])' + _S + r'{0,14}'
               r'(?:(?:赢|输|晋级|出线|夺冠|进决赛|打平)了?(?:没有?|吗|么)|([赢输])没\1|谁(?:赢|输|夺冠|晋级)|几比几|比分)'),
    re.compile(r'^(?!.{0,12}[你您我咱])' + _S + r'{0,16}(?:球队|比赛|决赛|联赛|世界杯|欧冠|英超|西甲|中超|国足|国乒|[男女](?:足|排|篮|乒)|[\u4e00-\u9fff]队|[Nn][Bb][Aa]|[Cc][Bb][Aa])' + _S + r'{0,8}(?:踢|打|比|表现|发挥)得?(?:怎么样|怎样|如何|咋样|好不好)'),
    re.compile(r'(?:航班|高铁|列车)' + _S + r'{0,12}(?:晚点|延误|几点到|取消了)' + _S + r'{0,3}[?？吗]?'),
    re.compile(r'(?:现任|目前的?|现在的?)' + _S + r'{0,12}(?:总统|首相|总理|市长|ceo|冠军|票房|排名)' + _S + r'{0,6}(?:是谁|多少|第几|[?？])', re.I),
    re.compile(r'实时' + _S + r'{0,10}(?:路况|票房|数据|疫情|排名|热度)'),
)

# --- 明确要求搜索 ----------------------------------------------------------------
_NET = r'(?:上网|网上|网络上|联网|去网上|互联网|百度|谷歌|google|必应|bing|微博|知乎|维基)'
_VERB = r'(?:搜索|搜一搜|搜搜|搜一?下|搜个|搜|查一查|查查|查一?下|查询|查|找一?找|找找|找一?下|找)'
_SEARCH_RES = (
    re.compile(_NET + r'(?:上|里)?(?:去|帮我|给我|替我)?' + _VERB, re.I),
    re.compile(_VERB + r'(?:一?下)?' + _NET, re.I),
    re.compile(r'百度一?下|谷歌一?下|google一?下|联网(?:查|搜|看)|^(?:联网|上网)[，,：:]', re.I),
    re.compile(r'(?:^|[，。！？,\s]|帮我|给我|替我|你|去|麻烦|请|再|能|可以)(?:搜索|搜一搜|搜搜|搜一?下|搜个|搜)(?!集|寻|身|救|罗|刮|查|肠|枯肠|索枯肠|捕|剿|刑|山检海)'),
)
_LOCAL_RE = re.compile(
    r'文件|目录|桌面|文档|[A-Za-z]\s*[盘:：]|磁盘|硬盘|电脑|内存|端口|进程|日志|代码|脚本|配置|清单|待办|任务|提醒|闹钟|歌|歌单|音乐|播放|听歌|聊天记录|记录|相册|照片|图片|手机|平板|项目|仓库|回收站|记忆|习惯')
_NOT_SEARCH_RE = re.compile(r'(?:不要|不用|别|不必|没有?|不想)(?:再)?(?:去|上|给我|帮我)?' + _S + r'{0,3}(?:搜|查|联网|上网|百度)|我(?:刚刚?|刚才|昨天|自己|已经|之前|去|在网上|上网)' + _S + r'{0,6}(?:搜|查)(?:了|过|到)|'
                            r'(?:你|您)(?:会|能不能|可以|能)?(?:上网|联网|搜索)(?:吗|么|[?？])|(?:搜索|搜)(?:引擎|算法|功能)|怎么(?:搜|查)|如何(?:搜|查)|搜(?:了|过|到)')
# He wants the result kept on the computer: the tools stay available.
KEEP_RE = re.compile(r'(?:保存|存成|存到|存进|写进|写到|写成|做成|整理成|生成|导出)' + _S + r'{0,14}(?:文件|文档|word|excel|表格|ppt|txt|桌面|文件夹)', re.I)


def _any(patterns, text):
    return any(p.search(text) for p in patterns)


def city_in(text):
    match = _CITY_RE.search(text)
    if match:
        return match.group(0)
    for match in _AREA_RE.finditer(re.sub(_DAY + r'|的|会|下雨|天气|气温|帮我|查一?下|看一?下|去|在|到', ' ', text)):
        if not _NOT_AREA.search(match.group(0)):
            return match.group(0)
    return ''


def asks_weather(text):
    felt = re.search(r'([冷热])不\1', text) and _CITY_RE.search(text)
    return bool(felt or _any(_WEATHER_RES, text)) and not _NOT_WEATHER_RE.search(text) and not _HERS_RE.search(text)


def _asks_news(text):
    return _any(_NEWS_RES, text) and not _NOT_NEWS_RE.search(text)


def _asks_price(text):
    return (_any(_PRICE_RES, text) and not _NOT_PRICE_RE.search(text)) or _any(_SCORE_RES, text)


def asks_search(text):
    if _NOT_SEARCH_RE.search(text):
        return False
    if _any(_SEARCH_RES[:3], text):
        return True
    return bool(_SEARCH_RES[3].search(text)) and not _LOCAL_RE.search(text)


# --- the query --------------------------------------------------------------------
_PRIVATE_RES = (
    re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+'),
    re.compile(r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)'),
    re.compile(r'(?<![\dA-Za-z])\d{15,19}[Xx]?(?!\d)|(?<!\d)\d{3,4}-\d{7,8}(?!\d)'),
    re.compile(r'(?:微信|qq|QQ|身份证|手机|电话|学号|工号|卡号|账号|邮箱)号?(?:码)?(?:是|为|[:：])?\s*[A-Za-z0-9_.-]{4,}'),
    re.compile(r'(?:我叫|我是|我的名字(?:是|叫)|本人)[\u4e00-\u9fffA-Za-z·]{2,8}'),
    re.compile(r'[\u4e00-\u9fff]{1,8}(?:路|街|巷|弄|大道)\d+(?:号|弄)?|\d+\s*(?:号楼|栋|幢|单元|室|楼)|[\u4e00-\u9fff]{2,8}(?:小区|花园|公寓|宿舍)'),
)
_LEAD_RE = re.compile(
    r'^(?:那|那么|对了|亲爱的|阮·?梅|梅梅|请问?|麻烦|劳驾|能不能|可不可以|可以|能|你|您|帮我|给我|替我|帮忙|去|再|来|先|我想(?:知道|问|查|搜)?(?:一?下)?|想(?:知道|问)(?:一?下)?|告诉我|说说|看看|看一?下|\s|[，,、：:])+')
_TAIL_RE = re.compile(r'(?:好吗|(?<![限银旅飞航发通])行吗|可以吗|好不好|谢谢你?|吧|呗|啊|呀|哦|呢|吗|么|\s|[。！？!?，,、~～.])+$')


_NAME = (r'[赵钱孙李周吴郑王冯陈蒋沈韩杨朱秦许何吕张孔曹严金魏陶姜谢邹苏潘葛范彭鲁韦马方任袁柳唐薛雷贺罗郝安常傅齐康余顾孟黄萧尹姚邵汪毛宋庞熊纪舒项董梁杜阮蓝闵季贾江颜郭梅林徐邱骆高夏蔡田胡霍万卢丁邓洪石崔龚程陆段侯武刘龙叶白赖乔曾关查游]'
         r'[\u4e00-\u9fff]{1,2}?')


def clean_query(text):
    """His request without who he is: only the part that names the topic."""
    text = str(text or '')
    for pattern in _PRIVATE_RES:
        text = pattern.sub(' ', text)
    parts = [p.strip() for p in re.split(r'[，。！？!?；;\n]', text) if p.strip()]
    wanted = [p for p in parts if asks_search(p) or _asks_news(p) or _asks_price(p) or asks_weather(p)]
    # What he tells about himself or his family is not part of the question.
    about_him = re.compile(r'我|咱|俺|本人|老婆|老公|孩子|爸|妈')
    kept = wanted or [p for p in parts if not about_him.search(p)] or []
    if wanted:
        i = parts.index(wanted[-1])
        kept += [p for p in parts[i + 1:] if not about_him.search(p) and len(p) > 1 and not _TAIL_RE.fullmatch(p)]
    out = []
    for part in dict.fromkeys(kept):
        part = _LEAD_RE.sub('', part)
        part = re.sub(r'^(?:' + _NET + r'(?:上|里)?)?(?:去|帮我|给我|替我)?' + _VERB + r'(?:一?下)?(?:' + _NET + r'(?:上|里)?)?', '', part, flags=re.I)
        part = re.sub(r'(?:百度|谷歌|google|联网|上网|网上)(?:一?下)?', '', _LEAD_RE.sub('', part), flags=re.I)
        part = re.sub(r'我们?(?:家)?的?(?:老板|领导|上司|经理|同事|老师|导师|同学|室友|朋友|邻居|客户|前任|对象|[男女]朋友|亲戚|医生|老婆|老公|爱人)(?:' + _NAME + r'(?=的))?(?:的)?', '', part)
        part = re.sub(r'我们?的|我们?家的?|我们?|咱们?的?|自己的?', '', part)
        part = _TAIL_RE.sub('', _LEAD_RE.sub('', part)).strip()
        if part:
            out.append(part)
    return ' '.join(' '.join(out).split())[:60]


_VAGUE_RE = re.compile(r'(?:这个|那个|它|这|那|这件事|那件事|这些|关于)?(?:是什么|的|事|东西|看|资料|信息|内容|答案)?')


def _date(text, now):
    """「明天」 as a real date, so that an old page does not match."""
    offset = 0
    for word, days in (('大后天', 3), ('后天', 2), ('明', 1), ('前天', -2), ('昨', -1)):
        if re.search(word + ('[天日早晚]' if word in '明昨' else ''), text):
            offset = days
            break
    else:
        match = re.search(r'(下)?(?:个)?(?:周|星期|礼拜)([一二三四五六日天末])', text)
        if match:
            target = '一二三四五六日'.find(match.group(2).replace('天', '日').replace('末', '六'))
            offset = (target - now.weekday()) % 7
            if match.group(1):
                offset = 7 - now.weekday() + target
        elif re.search(r'这几天|未来|接下来|最近|这两天|一周', text):
            return '%d年%d月%d日 未来几天' % (now.year, now.month, now.day)
    day = now + datetime.timedelta(days=offset)
    return '%d年%d月%d日' % (day.year, day.month, day.day)


# 「那边最近有什么新闻」 after a question about 青岛.
_THERE_RE = re.compile(r'(?<![你您我咱们他她家])(?:那边|那里|那儿|当地|那(?:座|个)城市)(?:的)?')


_FOLLOW_RE = re.compile(r'^(?:那|那么|哦|嗯|好|再|还有|[，,\s])*(?:' + _DAY + r'|[\u4e00-\u9fff]{2,6})(?:的)?(?:呢|的呢|怎么样|也查查|也看看)?[?？。]?$')
_CITY_REPLY_RE = re.compile(r'^(?:我?(?:现在)?(?:在|住在?|人在)|就|是|嗯|哦|[，,\s])*([\u4e00-\u9fffA-Za-z]{2,10}?)(?:市|这边|这里|吧|呀|啊|的|[。！!，,\s])*$')
_NO_CITY = re.compile(r'不|没|算|随便|谢|好的|知道|为什么|什么|哪|你|怎么|心情|哈|嗯|晚安')


def _only_when_or_where(text):
    """「明天呢」「那上海后天呢」, and not 「今天有点累」."""
    city = city_in(text)
    if not city and not re.search(_DAY, text):
        return False
    rest = re.sub(_DAY, '', text.replace(city, '') if city else text)
    return not re.sub(r'那么?|哦|嗯|好|再|还有|市|的|呢|怎么样|也|查查|看看|[，,。?？\s]', '', rest)


def _user_lines(history):
    return [str(m.get('content') or '') for m in (history or []) if isinstance(m, dict) and m.get('role') == 'user']


def _sky(text):
    return ('空气质量' if re.search(r'空气|pm2|雾霾', text, re.I) else '日出日落时间' if re.search(r'日出|日落|天亮|天黑', text) else '天气预报 气温')


def _weather(text, before, now):
    city = city_in(text)
    if not city:
        # 「明天呢」 after a question that named the city.
        for line in reversed(before[-4:]):
            city = city_in(line) if asks_weather(line) or _CITY_REPLY_RE.match(line) else ''
            if city:
                break
    if not city:
        return {'kind': 'weather', 'query': '', 'missing': 'city'}
    return {'kind': 'weather', 'query': '%s %s %s' % (city, _date(text, now), _sky(text)), 'missing': ''}


def _about_her(text):
    return bool(_HER_HABIT_RE.search(text) or _INTEREST_RE.search(text)) and not _NOW_RE.search(text) and not asks_search(text)


def wanted(text, history=(), now=None):
    """None, or {kind, query, missing}: what to look up for this message."""
    text = str(text or '').strip()
    now = now or datetime.datetime.now()
    if not text or len(text) > 600 or '```' in text:
        return None
    before = _user_lines(history)
    if before and before[-1].strip() == text:
        before = before[:-1]
    if _NOT_SEARCH_RE.search(text) or _about_her(text):
        return None
    if asks_weather(text):
        return _weather(text, before, now)
    if before and len(text) <= 14:
        last = before[-1]
        if asks_weather(last) or (len(before) > 1 and len(last) <= 14 and asks_weather(before[-2]) and city_in(last)):
            answer = _CITY_REPLY_RE.match(text)
            open_question = asks_weather(last) and not city_in(last) and not _weather(last, before[:-1], now)['query']
            if open_question and (city_in(text) or answer and not _NO_CITY.search(text)):
                city = city_in(text) or answer.group(1)
                return {'kind': 'weather', 'query': '%s %s %s' % (city, _date(last, now), _sky(last)), 'missing': ''}
            if not open_question and _FOLLOW_RE.match(text) and _only_when_or_where(text):
                return _weather(text, before, now)
    if _THERE_RE.search(text) and (asks_search(text) or _asks_news(text) or _asks_price(text)) and not _CITY_RE.search(text):
        place = next(filter(None, (city_in(line) for line in reversed(before[-4:]))), '')
        if not place:
            return {'kind': 'search' if asks_search(text) else 'news', 'query': '', 'missing': 'topic'}
        text = _THERE_RE.sub(place, text, count=1)
    search = asks_search(text)
    kind = 'search' if search else 'news' if _asks_news(text) else 'price' if _asks_price(text) else ''
    if not kind:
        return None
    query = clean_query(text)
    if search and _VAGUE_RE.fullmatch(query):
        # 「你去网上查一下」: about what he asked just before.
        query = clean_query(before[-1]) if before else ''
        if not query or _VAGUE_RE.fullmatch(query):
            return {'kind': kind, 'query': '', 'missing': 'topic'}
    if not query:
        return {'kind': kind, 'query': '', 'missing': 'topic'}
    if kind in ('news', 'price') and not re.search(r'\d{4}年', query):
        day = _date(text, now) if re.search(r'[明昨][天日早晚]|[前后]天', text) else _date('', now)
        query += ' ' + day
    return {'kind': kind, 'query': query, 'missing': ''}
