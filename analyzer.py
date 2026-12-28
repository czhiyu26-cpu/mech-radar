"""Domain intelligence for mechanical M.S. (workshop scheduling) job filtering.

Handles:
- Region / city normalization (全国省份为单位，城市仅作展示)
- Salary normalization to monthly k RMB lower/upper bounds
- Company nature classification (央国企 / 外企 / 私企)
- Target role track classification (结构工程师 / 工艺工程师 / IE/智能制造/调度 / 机械综合)
- Double-weekend (双休) & red-flag radar
- Tailored match scoring for Mechanical M.S. + Workshop Scheduling
- Raw JD paste parser for manual entry
"""

from __future__ import annotations

import hashlib
import html
from functools import lru_cache
import re
from typing import Any, Dict, List, Tuple

# City -> (region, canonical_city_cn)
CITY_MAP: Dict[str, Tuple[str, str]] = {
    # 湖北（region 以省为单位，city 显示具体城市）
    "武汉": ("湖北", "武汉"),
    "wuhan": ("湖北", "武汉"),
    "光谷": ("湖北", "武汉"),
    # 广东
    "广东": ("广东", "未注明"),
    "guangdong": ("广东", "未注明"),
    "广州": ("广东", "广州"),
    "guangzhou": ("广东", "广州"),
    "深圳": ("广东", "深圳"),
    "shenzhen": ("广东", "深圳"),
    "佛山": ("广东", "佛山"),
    "foshan": ("广东", "佛山"),
    "东莞": ("广东", "东莞"),
    "dongguan": ("广东", "东莞"),
    "珠海": ("广东", "珠海"),
    "zhuhai": ("广东", "珠海"),
    "惠州": ("广东", "惠州"),
    "huizhou": ("广东", "惠州"),
    "中山": ("广东", "中山"),
    "zhongshan": ("广东", "中山"),
    "江门": ("广东", "江门"),
    "肇庆": ("广东", "肇庆"),
    "汕头": ("广东", "汕头"),
    "湛江": ("广东", "湛江"),
    "清远": ("广东", "清远"),
    "顺德": ("广东", "佛山"),
    # 江苏
    "江苏": ("江苏", "未注明"),
    "jiangsu": ("江苏", "未注明"),
    "南京": ("江苏", "南京"),
    "nanjing": ("江苏", "南京"),
    "苏州": ("江苏", "苏州"),
    "suzhou": ("江苏", "苏州"),
    "无锡": ("江苏", "无锡"),
    "wuxi": ("江苏", "无锡"),
    "常州": ("江苏", "常州"),
    "changzhou": ("江苏", "常州"),
    "南通": ("江苏", "南通"),
    "nantong": ("江苏", "南通"),
    "昆山": ("江苏", "昆山"),
    "kunshan": ("江苏", "昆山"),
    "太仓": ("江苏", "太仓"),
    "taicang": ("江苏", "太仓"),
    "张家港": ("江苏", "张家港"),
    "zhangjiagang": ("江苏", "张家港"),
    "常熟": ("江苏", "常熟"),
    "changshu": ("江苏", "常熟"),
    "吴江": ("江苏", "苏州"),
    "江阴": ("江苏", "无锡"),
    "宜兴": ("江苏", "无锡"),
    "扬州": ("江苏", "扬州"),
    "yangzhou": ("江苏", "扬州"),
    "镇江": ("江苏", "镇江"),
    "zhenjiang": ("江苏", "镇江"),
    "泰州": ("江苏", "泰州"),
    "徐州": ("江苏", "徐州"),
    "xuzhou": ("江苏", "徐州"),
    "连云港": ("江苏", "连云港"),
    "lianyungang": ("江苏", "连云港"),
    "盐城": ("江苏", "盐城"),
    "淮安": ("江苏", "淮安"),
    "宿迁": ("江苏", "宿迁"),
    "湖北": ("湖北", "未注明"),
    "宜昌": ("湖北", "宜昌"), "襄阳": ("湖北", "襄阳"), "荆州": ("湖北", "荆州"),
    "黄冈": ("湖北", "黄冈"), "十堰": ("湖北", "十堰"), "孝感": ("湖北", "孝感"),
    "荆门": ("湖北", "荆门"), "鄂州": ("湖北", "鄂州"), "黄石": ("湖北", "黄石"),
    "咸宁": ("湖北", "咸宁"), "随州": ("湖北", "随州"),
    # 直辖市
    "北京": ("北京", "北京"), "beijing": ("北京", "北京"),
    "上海": ("上海", "上海"), "shanghai": ("上海", "上海"),
    "天津": ("天津", "天津"), "tianjin": ("天津", "天津"),
    "重庆": ("重庆", "重庆"), "chongqing": ("重庆", "重庆"),
    # 华北/东北
    "河北": ("河北", "未注明"), "石家庄": ("河北", "石家庄"), "唐山": ("河北", "唐山"),
    "保定": ("河北", "保定"), "廊坊": ("河北", "廊坊"), "秦皇岛": ("河北", "秦皇岛"),
    "山西": ("山西", "未注明"), "太原": ("山西", "太原"), "大同": ("山西", "大同"),
    "内蒙古": ("内蒙古", "未注明"), "呼和浩特": ("内蒙古", "呼和浩特"),
    "包头": ("内蒙古", "包头"), "鄂尔多斯": ("内蒙古", "鄂尔多斯"),
    "辽宁": ("辽宁", "未注明"), "沈阳": ("辽宁", "沈阳"), "大连": ("辽宁", "大连"),
    "鞍山": ("辽宁", "鞍山"),
    "吉林": ("吉林", "未注明"), "长春": ("吉林", "长春"),
    "黑龙江": ("黑龙江", "未注明"), "哈尔滨": ("黑龙江", "哈尔滨"),
    "大庆": ("黑龙江", "大庆"), "齐齐哈尔": ("黑龙江", "齐齐哈尔"),
    # 华东
    "浙江": ("浙江", "未注明"), "杭州": ("浙江", "杭州"), "hangzhou": ("浙江", "杭州"),
    "宁波": ("浙江", "宁波"), "温州": ("浙江", "温州"), "嘉兴": ("浙江", "嘉兴"),
    "绍兴": ("浙江", "绍兴"), "金华": ("浙江", "金华"), "台州": ("浙江", "台州"),
    "安徽": ("安徽", "未注明"), "合肥": ("安徽", "合肥"), "芜湖": ("安徽", "芜湖"),
    "蚌埠": ("安徽", "蚌埠"), "马鞍山": ("安徽", "马鞍山"),
    "福建": ("福建", "未注明"), "福州": ("福建", "福州"), "厦门": ("福建", "厦门"),
    "泉州": ("福建", "泉州"),
    "江西": ("江西", "未注明"), "南昌": ("江西", "南昌"), "九江": ("江西", "九江"),
    "赣州": ("江西", "赣州"),
    "山东": ("山东", "未注明"), "济南": ("山东", "济南"), "青岛": ("山东", "青岛"),
    "qingdao": ("山东", "青岛"), "烟台": ("山东", "烟台"), "潍坊": ("山东", "潍坊"),
    "威海": ("山东", "威海"), "淄博": ("山东", "淄博"),
    # 华中/华南
    "河南": ("河南", "未注明"), "郑州": ("河南", "郑州"), "洛阳": ("河南", "洛阳"),
    "新乡": ("河南", "新乡"),
    "湖南": ("湖南", "未注明"), "长沙": ("湖南", "长沙"), "株洲": ("湖南", "株洲"),
    "湘潭": ("湖南", "湘潭"),
    "广西": ("广西", "未注明"), "南宁": ("广西", "南宁"), "柳州": ("广西", "柳州"),
    "桂林": ("广西", "桂林"),
    "海南": ("海南", "未注明"), "海口": ("海南", "海口"), "三亚": ("海南", "三亚"),
    # 西南/西北
    "四川": ("四川", "未注明"), "成都": ("四川", "成都"), "chengdu": ("四川", "成都"),
    "绵阳": ("四川", "绵阳"), "德阳": ("四川", "德阳"), "乐山": ("四川", "乐山"),
    "贵州": ("贵州", "未注明"), "贵阳": ("贵州", "贵阳"), "遵义": ("贵州", "遵义"),
    "云南": ("云南", "未注明"), "昆明": ("云南", "昆明"), "曲靖": ("云南", "曲靖"),
    "西藏": ("西藏", "未注明"), "拉萨": ("西藏", "拉萨"),
    "陕西": ("陕西", "未注明"), "西安": ("陕西", "西安"), "xian": ("陕西", "西安"),
    "宝鸡": ("陕西", "宝鸡"), "咸阳": ("陕西", "咸阳"),
    "甘肃": ("甘肃", "未注明"), "兰州": ("甘肃", "兰州"),
    "青海": ("青海", "未注明"), "西宁": ("青海", "西宁"),
    "宁夏": ("宁夏", "未注明"), "银川": ("宁夏", "银川"),
    "新疆": ("新疆", "未注明"), "乌鲁木齐": ("新疆", "乌鲁木齐"),
    # 英文/拼音城市名（外企官网常见写法）
    "changsha": ("湖南", "长沙"), "hefei": ("安徽", "合肥"), "zhengzhou": ("河南", "郑州"),
    "jinan": ("山东", "济南"), "shenyang": ("辽宁", "沈阳"), "dalian": ("辽宁", "大连"),
    "xiamen": ("福建", "厦门"), "fuzhou": ("福建", "福州"), "kunming": ("云南", "昆明"),
    "harbin": ("黑龙江", "哈尔滨"), "changchun": ("吉林", "长春"), "shijiazhuang": ("河北", "石家庄"),
    "taiyuan": ("山西", "太原"), "nanchang": ("江西", "南昌"), "guiyang": ("贵州", "贵阳"),
    "nanning": ("广西", "南宁"), "lanzhou": ("甘肃", "兰州"), "urumqi": ("新疆", "乌鲁木齐"),
    "hohhot": ("内蒙古", "呼和浩特"), "haikou": ("海南", "海口"), "ningbo": ("浙江", "宁波"),
    "wenzhou": ("浙江", "温州"), "jiaxing": ("浙江", "嘉兴"), "shaoxing": ("浙江", "绍兴"),
    "jinhua": ("浙江", "金华"), "taizhou": ("浙江", "台州"), "wuhu": ("安徽", "芜湖"),
    "bengbu": ("安徽", "蚌埠"), "maanshan": ("安徽", "马鞍山"), "quanzhou": ("福建", "泉州"),
    "jiujiang": ("江西", "九江"), "ganzhou": ("江西", "赣州"), "yantai": ("山东", "烟台"),
    "weifang": ("山东", "潍坊"), "weihai": ("山东", "威海"), "zibo": ("山东", "淄博"),
    "luoyang": ("河南", "洛阳"), "xinxiang": ("河南", "新乡"), "zhuzhou": ("湖南", "株洲"),
    "xiangtan": ("湖南", "湘潭"), "liuzhou": ("广西", "柳州"), "guilin": ("广西", "桂林"),
    "sanya": ("海南", "三亚"), "mianyang": ("四川", "绵阳"), "deyang": ("四川", "德阳"),
    "leshan": ("四川", "乐山"), "zunyi": ("贵州", "遵义"), "qujing": ("云南", "曲靖"),
    "lhasa": ("西藏", "拉萨"), "baoji": ("陕西", "宝鸡"), "xianyang": ("陕西", "咸阳"),
    "xining": ("青海", "西宁"), "yinchuan": ("宁夏", "银川"), "tangshan": ("河北", "唐山"),
    "baoding": ("河北", "保定"), "langfang": ("河北", "廊坊"), "qinhuangdao": ("河北", "秦皇岛"),
    "datong": ("山西", "大同"), "baotou": ("内蒙古", "包头"), "ordos": ("内蒙古", "鄂尔多斯"),
    "anshan": ("辽宁", "鞍山"), "daqing": ("黑龙江", "大庆"), "qiqihar": ("黑龙江", "齐齐哈尔"),
    "yichang": ("湖北", "宜昌"), "xiangyang": ("湖北", "襄阳"), "jingzhou": ("湖北", "荆州"),
    "huanggang": ("湖北", "黄冈"), "shiyan": ("湖北", "十堰"), "xiaogan": ("湖北", "孝感"),
    "jingmen": ("湖北", "荆门"), "ezhou": ("湖北", "鄂州"), "huangshi": ("湖北", "黄石"),
    "xianning": ("湖北", "咸宁"), "suizhou": ("湖北", "随州"), "jiangmen": ("广东", "江门"),
    "zhaoqing": ("广东", "肇庆"), "shantou": ("广东", "汕头"), "zhanjiang": ("广东", "湛江"),
    "qingyuan": ("广东", "清远"), "shunde": ("广东", "佛山"), "taicang": ("江苏", "太仓"),
    "zhangjiagang": ("江苏", "张家港"), "changshu": ("江苏", "常熟"), "jiangyin": ("江苏", "无锡"),
    "yixing": ("江苏", "无锡"), "huaian": ("江苏", "淮安"), "suqian": ("江苏", "宿迁"),
    "yancheng": ("江苏", "盐城"), "xi'an": ("陕西", "西安"),
    # 英文省份名（只定省，城市未注明）
    "hubei": ("湖北", "未注明"), "hunan": ("湖南", "未注明"), "jiangxi": ("江西", "未注明"),
    "anhui": ("安徽", "未注明"), "fujian": ("福建", "未注明"), "shandong": ("山东", "未注明"),
    "henan": ("河南", "未注明"), "hebei": ("河北", "未注明"), "shanxi": ("山西", "未注明"),
    "liaoning": ("辽宁", "未注明"), "jilin": ("吉林", "未注明"), "heilongjiang": ("黑龙江", "未注明"),
    "zhejiang": ("浙江", "未注明"), "guangxi": ("广西", "未注明"), "hainan": ("海南", "未注明"),
    "sichuan": ("四川", "未注明"), "guizhou": ("贵州", "未注明"), "yunnan": ("云南", "未注明"),
    "shaanxi": ("陕西", "未注明"), "gansu": ("甘肃", "未注明"), "qinghai": ("青海", "未注明"),
    "ningxia": ("宁夏", "未注明"), "xinjiang": ("新疆", "未注明"), "tibet": ("西藏", "未注明"),
    "xizang": ("西藏", "未注明"), "neimenggu": ("内蒙古", "未注明"),
    # 补齐地级市/自治州（国聘全国数据实测出现）
    "自贡": ("四川", "自贡"), "宜宾": ("四川", "宜宾"), "泸州": ("四川", "泸州"),
    "南充": ("四川", "南充"), "达州": ("四川", "达州"), "攀枝花": ("四川", "攀枝花"),
    "岳阳": ("湖南", "岳阳"), "常德": ("湖南", "常德"), "衡阳": ("湖南", "衡阳"),
    "郴州": ("湖南", "郴州"), "南阳": ("河南", "南阳"), "开封": ("河南", "开封"),
    "许昌": ("河南", "许昌"), "东营": ("山东", "东营"), "枣庄": ("山东", "枣庄"),
    "临沂": ("山东", "临沂"), "济宁": ("山东", "济宁"), "泰安": ("山东", "泰安"),
    "日照": ("山东", "日照"), "滨州": ("山东", "滨州"), "德州": ("山东", "德州"),
    "聊城": ("山东", "聊城"), "菏泽": ("山东", "菏泽"), "沧州": ("河北", "沧州"),
    "邯郸": ("河北", "邯郸"), "邢台": ("河北", "邢台"), "衡水": ("河北", "衡水"),
    "承德": ("河北", "承德"), "张家口": ("河北", "张家口"), "雄安新区": ("河北", "雄安新区"),
    "忻州": ("山西", "忻州"), "运城": ("山西", "运城"), "临汾": ("山西", "临汾"),
    "长治": ("山西", "长治"), "晋城": ("山西", "晋城"), "晋中": ("山西", "晋中"),
    "通辽": ("内蒙古", "通辽"), "赤峰": ("内蒙古", "赤峰"), "乌海": ("内蒙古", "乌海"),
    "呼伦贝尔": ("内蒙古", "呼伦贝尔"), "乌兰察布": ("内蒙古", "乌兰察布"),
    "铁岭": ("辽宁", "铁岭"), "锦州": ("辽宁", "锦州"), "营口": ("辽宁", "营口"),
    "盘锦": ("辽宁", "盘锦"), "葫芦岛": ("辽宁", "葫芦岛"), "抚顺": ("辽宁", "抚顺"),
    "本溪": ("辽宁", "本溪"), "丹东": ("辽宁", "丹东"), "吉林市": ("吉林", "吉林市"),
    "四平": ("吉林", "四平"), "延边": ("吉林", "延边"), "鸡西": ("黑龙江", "鸡西"),
    "双鸭山": ("黑龙江", "双鸭山"), "牡丹江": ("黑龙江", "牡丹江"), "佳木斯": ("黑龙江", "佳木斯"),
    "舟山": ("浙江", "舟山"), "湖州": ("浙江", "湖州"), "衢州": ("浙江", "衢州"),
    "丽水": ("浙江", "丽水"), "宣城": ("安徽", "宣城"), "铜陵": ("安徽", "铜陵"),
    "安庆": ("安徽", "安庆"), "滁州": ("安徽", "滁州"), "阜阳": ("安徽", "阜阳"),
    "宿州": ("安徽", "宿州"), "六安": ("安徽", "六安"), "亳州": ("安徽", "亳州"),
    "池州": ("安徽", "池州"), "黄山": ("安徽", "黄山"), "淮南": ("安徽", "淮南"),
    "淮北": ("安徽", "淮北"), "南平": ("福建", "南平"), "莆田": ("福建", "莆田"),
    "漳州": ("福建", "漳州"), "龙岩": ("福建", "龙岩"), "宁德": ("福建", "宁德"),
    "三明": ("福建", "三明"), "萍乡": ("江西", "萍乡"), "景德镇": ("江西", "景德镇"),
    "新余": ("江西", "新余"), "鹰潭": ("江西", "鹰潭"), "宜春": ("江西", "宜春"),
    "上饶": ("江西", "上饶"), "吉安": ("江西", "吉安"), "抚州": ("江西", "抚州"),
    "韶关": ("广东", "韶关"), "梅州": ("广东", "梅州"), "汕尾": ("广东", "汕尾"),
    "河源": ("广东", "河源"), "阳江": ("广东", "阳江"), "茂名": ("广东", "茂名"),
    "揭阳": ("广东", "揭阳"), "潮州": ("广东", "潮州"), "云浮": ("广东", "云浮"),
    "防城港": ("广西", "防城港"), "北海": ("广西", "北海"), "钦州": ("广西", "钦州"),
    "玉林": ("广西", "玉林"), "百色": ("广西", "百色"), "梧州": ("广西", "梧州"),
    "三沙": ("海南", "三沙"), "文昌": ("海南", "文昌"), "琼海": ("海南", "琼海"),
    "儋州": ("海南", "儋州"), "昌江": ("海南", "昌江"), "毕节": ("贵州", "毕节"),
    "六盘水": ("贵州", "六盘水"), "安顺": ("贵州", "安顺"), "铜仁": ("贵州", "铜仁"),
    "黔东南": ("贵州", "黔东南"), "黔南": ("贵州", "黔南"), "黔西南": ("贵州", "黔西南"),
    "玉溪": ("云南", "玉溪"), "保山": ("云南", "保山"), "昭通": ("云南", "昭通"),
    "丽江": ("云南", "丽江"), "普洱": ("云南", "普洱"), "临沧": ("云南", "临沧"),
    "红河": ("云南", "红河"), "楚雄": ("云南", "楚雄"), "大理": ("云南", "大理"),
    "怒江": ("云南", "怒江"), "迪庆": ("云南", "迪庆"), "西双版纳": ("云南", "西双版纳"),
    "凯里": ("贵州", "凯里"), "慈溪": ("浙江", "慈溪"), "阿里": ("西藏", "阿里"), "日喀则": ("西藏", "日喀则"), "林芝": ("西藏", "林芝"),
    "昌都": ("西藏", "昌都"), "山南": ("西藏", "山南"), "那曲": ("西藏", "那曲"),
    "榆林": ("陕西", "榆林"), "延安": ("陕西", "延安"), "汉中": ("陕西", "汉中"),
    "渭南": ("陕西", "渭南"), "安康": ("陕西", "安康"), "商洛": ("陕西", "商洛"),
    "铜川": ("陕西", "铜川"), "酒泉": ("甘肃", "酒泉"), "天水": ("甘肃", "天水"),
    "白银": ("甘肃", "白银"), "金昌": ("甘肃", "金昌"), "嘉峪关": ("甘肃", "嘉峪关"),
    "海西": ("青海", "海西"), "海东": ("青海", "海东"), "吴忠": ("宁夏", "吴忠"),
    "石嘴山": ("宁夏", "石嘴山"), "固原": ("宁夏", "固原"), "中卫": ("宁夏", "中卫"),
    "伊犁": ("新疆", "伊犁"), "塔城": ("新疆", "塔城"), "昌吉": ("新疆", "昌吉"),
    "克拉玛依": ("新疆", "克拉玛依"), "吐鲁番": ("新疆", "吐鲁番"), "哈密": ("新疆", "哈密"),
    "喀什": ("新疆", "喀什"), "阿克苏": ("新疆", "阿克苏"), "巴音郭楞": ("新疆", "巴音郭楞"),

}

SOE_KEYWORDS = [
    "中船", "中国船舶", "航天", "航空工业", "航发", "中国航发", "中航", "兵器", "兵装",
    "中车", "中国中车", "中铝", "中冶", "中建", "中铁", "中交", "中电科", "中国电科",
    "中国电子", "中广核", "中核", "国家电网", "南方电网", "国家能源", "华能", "华电",
    "大唐", "三峡", "国机", "东风", "一汽", "长安汽车", "上汽", "广汽", "北汽",
    "华润", "招商局", "中远", "中粮", "中化", "宝武", "武钢", "鞍钢", "烽火",
    "中国信科", "中国通号", "中国商飞", "徐工", "研究院", "研究所", "设计院",
    "实验室", "国资", "国有", "央企", "国企", "中国移动", "中国电信", "中国联通",
    "中国石化", "中国石油", "中海油", "中煤", "中国邮政", "保利", "新兴际华",
    "长飞", "华工科技", "高德红外", "中创新航", "南京熊猫", "南瑞", "国电南瑞",
]

MNC_KEYWORDS = [
    "bosch", "博世", "siemens", "西门子", "continental", "大陆集团", "大陆汽车",
    "schaeffler", "舍弗勒", "zf", "采埃孚", "abb", "schneider", "施耐德",
    "honeywell", "霍尼韦尔", "danfoss", "丹佛斯", "volvo", "沃尔沃", "jabil", "捷普",
    "borgwarner", "博格华纳", "eaton", "伊顿", "emerson", "艾默生", "cummins", "康明斯",
    "atlas copco", "阿特拉斯", "valeo", "法雷奥", "autoliv", "奥托立夫", "magna", "麦格纳",
    "flex", "伟创力", "bsh", "博西", "philips", "飞利浦", "ge ", "通用电气", "3m",
    "caterpillar", "卡特彼勒", "hitachi", "日立", "mitsubishi", "三菱", "panasonic", "松下",
    "denso", "电装", "aisin", "爱信", "toyota", "丰田", "honda", "本田", "tesla", "特斯拉",
    "apple", "微软", "microsoft", "intel", "英特尔", "amd", "nvidia", "英伟达",
    "festool", "festo", "费斯托", "smc", "omron", "欧姆龙", "keyence", "基恩士",
    "rockwell", "罗克韦尔", "skf", "斯凯孚", "timken", "铁姆肯", "parker", "派克",
    "外企", "外资", "合资", "德企", "美企", "日企",
]

WLB_POSITIVE = [
    "双休", "周末双休", "五天八小时", "5天8小时", "做五休二", "五险一金",
    "六险二金", "弹性工作", "不加班", "年假", "带薪年假", "补充医疗",
    "企业年金", "hybrid", "flexible working",
]

WLB_RISK = [
    "单休", "大小周", "月休4天", "月休四天", "单双休", "两班倒", "三班倒",
    "倒班", "夜班", "白夜班", "接受加班", "高强度", "长期驻厂", "常驻现场",
    "驻外", "频繁出差", "适应出差", "服从调配", "无责底薪",
]

SCHEDULING_KEYWORDS = [
    "车间调度", "排程", "排产", "aps", "mes", "工业工程", "ie工程师", "精益生产",
    "智能制造", "数字化工厂", "数字孪生", "flexsim", "plant simulation",
    "运筹", "优化算法", "调度算法", "生产计划", "pmc", "物料计划", "供应链",
    "产线平衡", "节拍", "工艺规划", "capp", "智能工厂", "工业互联网", "生产运营",
    "manufacturing engineering", "industrial engineering", "production planning",
    "lean manufacturing", "scheduling", "smart manufacturing", "digital manufacturing",
]

PROCESS_KEYWORDS = [
    "工艺", "me工程师", "pe工程师", "制造工程", "制程", "装配工艺", "机加工艺",
    "焊接工艺", "涂装工艺", "冲压工艺", "模具工艺", "产线工艺", "工艺优化",
    "工艺规划", "工艺设计", "工装夹具", "process engineer", "manufacturing engineer",
    "production engineer", "tooling", "machining", "assembly process",
]

STRUCTURE_KEYWORDS = [
    "结构", "机械设计", "机械工程", "机构设计", "非标自动化", "自动化设备",
    "传动", "减速器", "壳体", "热设计", "仿真分析", "有限元", "cae", "solidworks",
    "creo", "proe", "catia", "ug", "nx", "ansys", "mechanical engineer",
    "mechanical design", "structural engineer", "cad",
]

MASTER_POSITIVE = [
    "硕士", "研究生", "master", "m.s.", "985", "211", "双一流", "研发", "算法", "管培",
]


def make_job_id(source: str, external_id: str, company: str, title: str, city: str) -> str:
    """Create deterministic ID for deduplication across crawls."""
    norm_company = re.sub(r"[\s（）()股份有限公司有限责任公司集团]+", "", company.lower())
    norm_title = re.sub(r"[\s\-_/（）()]+", "", title.lower())
    norm_city = re.sub(r"\s+", "", city.lower())
    if external_id:
        raw = f"{source}:{external_id}"
    else:
        raw = f"{norm_company}|{norm_title}|{norm_city}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def make_dedup_key(company: str, title: str, city: str) -> str:
    norm_company = re.sub(r"[\s（）()股份有限公司有限责任公司]+", "", company.lower())
    norm_title = re.sub(r"[\s\-_/（）()]+", "", title.lower())
    norm_city = re.sub(r"\s+", "", city.lower())
    return f"{norm_company}|{norm_title}|{norm_city}"


PROVINCES = {
    "北京", "天津", "上海", "重庆", "河北", "山西", "内蒙古", "辽宁", "吉林",
    "黑龙江", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北",
    "湖南", "广东", "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西",
    "甘肃", "青海", "宁夏", "新疆",
}
# 不是城市的地名/占位词，永不进城市列表
NON_CITY = {
    "未注明", "未标注", "全国", "全国各地", "海外", "国外", "南美洲", "北美洲",
    "欧洲", "亚洲", "非洲", "大洋洲", "远程", "异地", "其他", "新加坡",
}
_OVERSEAS_RE = re.compile(r"海外|国外|南美洲|北美洲|欧洲|非洲|大洋洲|新加坡|overseas|abroad", re.I)


MUNICIPALITIES = {"北京", "天津", "上海", "重庆"}


def is_real_city(city: str) -> bool:
    """城市下拉只收真实中文城市名：纯汉字、非省份（直辖市除外）、非区县、非占位词。"""
    s = (city or "").strip()
    if s in MUNICIPALITIES:
        return True
    return (
        bool(s) and s not in PROVINCES and s not in NON_CITY
        and not s.endswith(("区", "县"))
        and bool(re.fullmatch(r"[\u4e00-\u9fa5]{2,8}", s))
    )


def _key_matches(key: str, low: str, squashed: str) -> bool:
    if key.isascii():
        # 英文城市名须整词匹配，避免 Bao/He/Su 之类碎片误命中；去空格形兼容 "Xi an"
        pat = r"(?<![a-z])" + re.escape(key) + r"(?![a-z])"
        return bool(re.search(pat, low)) or bool(re.search(pat, squashed))
    return key in low


def normalize_location(raw_location: str) -> Tuple[str, str]:
    """Return (region, city). Region 以省为单位；只有省份时 city=未注明，省份永不当城市；
    英文城市名映射中文；无法识别的英文碎片 city=未注明、region=其他；海外 city=海外。"""
    if not raw_location:
        return ("其他", "未注明")
    text = str(raw_location).strip()
    low = text.lower()
    squashed = re.sub(r"[\s'’\-]", "", low)
    # 先匹配具体城市（city 非未注明者），再匹配省份
    for key, (region, city_cn) in CITY_MAP.items():
        if city_cn == "未注明":
            continue
        if _key_matches(key, low, squashed):
            return (region, city_cn)
    for key, (region, city_cn) in CITY_MAP.items():
        if city_cn != "未注明":
            continue
        if _key_matches(key, low, squashed):
            return (region, "未注明")
    if _OVERSEAS_RE.search(text):
        return ("其他", "海外")
    # 未收录的中文地名：取第一个汉字词元，去省/市后缀后若是省份则只定省
    for token in re.split(r"[,，;/、\s\-]+", text):
        token = token.strip()
        if not token or not re.search(r"[\u4e00-\u9fa5]", token):
            continue
        name = re.sub(r"(省|市|自治区|自治州|地区|盟)$", "", token)
        if name in PROVINCES:
            return (name, "未注明")
        if name in NON_CITY or token in NON_CITY:
            continue
        if is_real_city(name):
            return ("其他", name)
    return ("其他", "未注明")


def canonical_city(raw_city: str) -> str:
    """任意地点写法 -> 规范中文城市名；省份/英文碎片/占位词 -> 未注明（海外 -> 海外）。"""
    s = (raw_city or "").strip()
    if not s:
        return "未注明"
    return normalize_location(s)[1]


def clean_locations(raw_locs) -> List[str]:
    """清洗 locations 列表：拆「省-市」、映射英文、去掉省份名与碎片，只留真实中文城市。"""
    out: List[str] = []
    for raw in raw_locs or []:
        if not raw:
            continue
        for part in re.split(r"[,，;/、]+", str(raw)):
            part = part.strip()
            if not part:
                continue
            # 「湖北-武汉」逐段取城市；整段先试（英文带空格城市名）
            city = canonical_city(part)
            if is_real_city(city) and city not in out:
                out.append(city)
                continue
            for seg in re.split(r"[\-\s]+", part):
                c = canonical_city(seg)
                if is_real_city(c) and c not in out:
                    out.append(c)
    return out


def parse_salary(
    salary_text: str,
    min_wage: float = 0,
    max_wage: float = 0,
    months: int = 12,
    is_negotiable: bool = False,
) -> Dict[str, Any]:
    """Normalize salary to monthly k RMB and evaluate >=10k target."""
    text = (salary_text or "").strip()
    m_count = months if months and 12 <= months <= 24 else 12

    # Case 1: numeric wages from structured API (e.g. iguopin yuan/month)
    if min_wage and min_wage > 0:
        min_k = round(min_wage / 1000.0, 1) if min_wage > 100 else round(float(min_wage), 1)
        max_k = round(max_wage / 1000.0, 1) if max_wage > 100 else round(float(max_wage or min_k), 1)
        if max_k < min_k:
            max_k = min_k
        suffix = f" · {m_count}薪" if m_count > 12 else ""
        disp = f"{_fmt_k(min_k)}–{_fmt_k(max_k)}k{suffix}"
        return {
            "salary_text": disp,
            "salary_min_k": min_k,
            "salary_max_k": max_k,
            "salary_pass": 1 if (min_k >= 10.0) else 0,
        }

    if is_negotiable or not text or any(k in text for k in ("面议", "薪资面议", "negotiable", "面谈")):
        return {
            "salary_text": "面议",
            "salary_min_k": -1.0,
            "salary_max_k": -1.0,
            "salary_pass": 1,  # Don't drop SOE/MNC negotiable roles
        }

    # Check N薪 in text
    m_match = re.search(r"(\d{2})\s*薪", text)
    if m_match:
        m_count = int(m_match.group(1))

    # Annual salary: e.g. 15-22万/年, 18W-25W, 年薪20万
    annual_match = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:[-–—~至到]\s*(\d+(?:\.\d+)?))?\s*[wW万](?:\s*/\s*年|元/年|年薪)?",
        text,
    )
    is_annual = ("年" in text) or (
        annual_match is not None and float(annual_match.group(1)) >= 8.0 and "k" not in text.lower() and "月" not in text
    )
    if annual_match and is_annual:
        low_w = float(annual_match.group(1))
        high_w = float(annual_match.group(2) or low_w)
        min_k = round((low_w * 10.0) / 12.0, 1)
        max_k = round((high_w * 10.0) / 12.0, 1)
        annual_hint = f"{_fmt_k(low_w)}W/年" if abs(low_w - high_w) < 0.05 else f"{_fmt_k(low_w)}-{_fmt_k(high_w)}W/年"
        k_range = f"{_fmt_k(min_k)}k/月" if abs(min_k - max_k) < 0.05 else f"{_fmt_k(min_k)}–{_fmt_k(max_k)}k/月"
        return {
            "salary_text": f"{k_range}（约{annual_hint}）",
            "salary_min_k": min_k,
            "salary_max_k": max_k,
            "salary_pass": 1 if (min_k >= 10.0) else 0,
        }

    if annual_match and not is_annual:
        lo, hi = annual_match.groups()
        return parse_salary(f"{float(lo)*10:.2f}-{float(hi or lo)*10:.2f}k", months=m_count)

    # Monthly k: e.g. 12-18K, 12k-20k
    k_match = re.search(r"(\d+(?:\.\d+)?)\s*[kK千]?\s*[-–—~至到]\s*(\d+(?:\.\d+)?)\s*[kK千]", text)
    if k_match:
        min_k = float(k_match.group(1))
        max_k = float(k_match.group(2))
        if min_k > 100:
            min_k /= 1000.0
        if max_k > 100:
            max_k /= 1000.0
        suffix = f" · {m_count}薪" if m_count > 12 else ""
        return {
            "salary_text": f"{_fmt_k(min_k)}–{_fmt_k(max_k)}k{suffix}",
            "salary_min_k": round(min_k, 1),
            "salary_max_k": round(max_k, 1),
            "salary_pass": 1 if (min_k >= 10.0) else 0,
        }

    single = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[kK千](?:/月)?(?:\s*·?\s*\d{2}薪)?", text)
    if single:
        return parse_salary(f"{single[1]}-{single[1]}k", months=m_count)

    # Monthly yuan: e.g. 10000-15000元/月
    y_match = re.search(r"(\d{4,5})\s*[-–—~至到]\s*(\d{4,5})", text)
    if y_match:
        min_k = round(float(y_match.group(1)) / 1000.0, 1)
        max_k = round(float(y_match.group(2)) / 1000.0, 1)
        suffix = f" · {m_count}薪" if m_count > 12 else ""
        return {
            "salary_text": f"{_fmt_k(min_k)}–{_fmt_k(max_k)}k{suffix}",
            "salary_min_k": min_k,
            "salary_max_k": max_k,
            "salary_pass": 1 if (min_k >= 10.0) else 0,
        }

    # Daily internship pay: e.g. 200-300/天
    if "天" in text or "日" in text:
        return {
            "salary_text": text[:24],
            "salary_min_k": 0.0,
            "salary_max_k": 0.0,
            "salary_pass": 0,
        }

    return {
        "salary_text": text[:28] or "面议",
        "salary_min_k": -1.0,
        "salary_max_k": -1.0,
        "salary_pass": 1,
    }


def _fmt_k(val: float) -> str:
    return str(int(val)) if abs(val - int(val)) < 0.05 else f"{val:.1f}"


def classify_company_type(company: str, source: str = "", raw_hint: str = "") -> str:
    combined = f"{company} {raw_hint}".lower()
    if source == "smartrecruiters":
        return "外企"
    for kw in MNC_KEYWORDS:
        if kw in combined:
            return "外企"
    for kw in SOE_KEYWORDS:
        if kw in combined:
            return "央国企"
    if source == "iguopin":
        # 国聘网绝大多数为央国企及下属单位，但也包含部分重点民企
        if any(k in combined for k in ("科技", "智能", "生物", "医疗", "电子")) and not any(
            k in combined for k in ("中国", "中", "国", "省", "市", "研")
        ):
            return "私企"
        return "央国企"
    return "私企"


def has_keyword(text: str, key: str) -> bool:
    if key.isascii() and len(key) <= 5:
        return re.search(r"(?<![a-z])" + re.escape(key) + r"(?![a-z])", text, re.I) is not None
    return key in text


def classify_role_track(title: str, description: str = "") -> str:
    t = title.lower()
    d = (description or "").lower()
    # Direct title signals take priority
    if any(has_keyword(t, k) for k in ("调度", "排程", "排产", "ie", "工业工程", "智能制造", "mes", "aps", "生产计划", "精益", "pmc", "production planning", "industrial engineer", "smart manufacturing", "supply chain", "物料计划")):
        return "IE/智能制造/调度"
    if any(has_keyword(t, k) for k in ("结构", "机构", "热设计", "mechanical design", "structural", "机械设计")):
        return "结构工程师"
    if any(has_keyword(t, k) for k in ("工艺", "制程", "me", "pe", "制造工程", "process", "manufacturing engineer", "模具", "焊接", "装配", "机加", "产线")):
        return "工艺工程师"
    # Fallback to JD signals
    if any(has_keyword(d, k) for k in ("车间调度", "排程", "aps", "mes", "精益生产", "工业工程")):
        return "IE/智能制造/调度"
    if any(has_keyword(d, k) for k in ("结构设计", "solidworks", "creo", "catia", "非标")):
        return "结构工程师"
    if any(has_keyword(d, k) for k in ("工艺规划", "工艺文件", "工装夹具", "制程优化")):
        return "工艺工程师"
    return "机械综合"


def is_mechanical_relevant(title: str, description: str = "") -> bool:
    """Filter out unrelated jobs (e.g. finance, sales, pure HR, software frontend)."""
    t = title.lower()
    # Hard exclusions in title
    exclude_title = [
        "销售", "商务", "市场", "财务", "会计", "出纳", "审计", "法务", "行政",
        "人事", "hr", "招聘", "前台", "保安", "司机", "厨师", "保洁", "客服",
        "直播", "主播", "新媒体", "文案", "平面设计", "ui设计", "前端", "安卓",
        "ios", "期货", "证券", "基金", "投资", "风控", "银行", "保险", "医生",
        "护士", "临床", "医药代表", "采购员", "跟单", "外贸", "翻译", "教师",
        "辅导员", "党务", "纪检", "宣传", "法务", "合规", "税务", "涂料",
    ]
    if any(ex in t for ex in exclude_title):
        return False

    include_title = [
        "机械", "结构", "工艺", "制造", "工业工程", "ie", "me", "pe", "mes",
        "aps", "调度", "排程", "排产", "精益", "自动化", "设备", "机器人",
        "机电", "产线", "模具", "工装", "夹具", "热管理", "热设计", "仿真",
        "cae", "cad", "生产计划", "pmc", "物料计划", "质量", "品控", "研发",
        "工程师", "mechanical", "process", "manufacturing", "industrial",
        "production", "automation", "structural", "tooling", "lean", "quality",
        "planning", "supply chain", "logistics", "engineering",
    ]
    if any(inc in t for inc in include_title):
        # If title only matched generic "工程师"/"研发"/"质量"/"engineering", check JD for mech/mfg context
        generic_only = not any(
            k in t
            for k in (
                "机械", "结构", "工艺", "制造", "工业工程", "ie", "me", "pe", "mes",
                "aps", "调度", "排程", "精益", "自动化", "设备", "机器人", "机电",
                "产线", "模具", "热管理", "仿真", "生产计划", "pmc", "物料计划",
                "mechanical", "process", "manufacturing", "industrial", "production",
                "structural", "lean", "planning",
            )
        )
        if generic_only:
            d = (description or "").lower()
            return any(
                k in d
                for k in (
                    "机械", "工艺", "结构", "制造", "车间", "产线", "solidworks",
                    "cad", "ug", "catia", "creo", "mes", "aps", "精益", "工业工程",
                    "mechanical", "manufacturing", "production", "process",
                )
            )
        return True
    return False


def analyze_wlb(description: str, company_type: str, title: str = "") -> Tuple[str, List[str], List[str]]:
    """Return (wlb_status, positive_evidence, risk_tags)."""
    text = f"{title}\n{description}".lower()
    text = re.sub(r"(?:没有|无需|不用|无|不需要|不安排|不含|不涉及)(?:上|接受)?(?:倒班|夜班|单休|加班)", "", text)
    pos_hits = [kw for kw in WLB_POSITIVE if kw in text]
    risk_hits = [kw for kw in WLB_RISK if kw in text]
    if re.search(r"(?:非|不是|不保证|不能保证|无|不支持|不实行|取消)(?:周末)?双休|双休(?:不保证|无法保证)", text):
        risk_hits.insert(0, "双休无保障")
    if risk_hits:
        return ("risk", pos_hits[:4], risk_hits[:5])
    if "双休" in text or "做五休二" in text:
        return ("confirmed_double", pos_hits[:4], [])
    return ("unknown", pos_hits[:4], [])


def compute_match_detail(
    title: str,
    description: str,
    region: str,
    company_type: str,
    role_track: str,
    salary_min_k: float,
    salary_pass: int,
    wlb_status: str,
    education: str = "",
) -> Tuple[int, List[str], List[Dict[str, str]]]:
    """Score 0-100 and generate transparent Otta-style match breakdown reasons."""
    text = f"{title}\n{description}".lower()
    score = 34
    tags: List[str] = []
    reasons: List[Dict[str, str]] = []

    if education.startswith("博士"):
        return 15, ["学历：博士"], [{"kind": "neutral", "text": "学历：博士"}]

    # 1. Location fit (理想三省 湖北/广东/江苏)
    if region in ("湖北", "广东", "江苏"):
        score += 14
        reasons.append({"kind": "pos", "text": f"目标区域：{region}"})
    else:
        score -= 4
        reasons.append({"kind": "warn", "text": f"非重点目标区域（{region}），保留但优先级靠后"})

    # 2. Workshop scheduling / IE / smart manufacturing synergy
    sched_hits = [k for k in SCHEDULING_KEYWORDS if has_keyword(text, k)]
    if sched_hits:
        score += min(18, 12 + len(sched_hits) * 2)
        nice_hits = [k.upper() if k.isascii() and len(k) <= 4 else k for k in sched_hits[:3]]
        tags.extend(nice_hits[:2])
        reasons.append({"kind": "pos", "text": f"调度/智能制造契合：{'、'.join(nice_hits)}"})

    # 3. Core role fit (工艺 / 结构)
    if role_track == "工艺工程师":
        score += 11
        tags.append("工艺方向对口")
        reasons.append({"kind": "pos", "text": "核心目标岗：工艺工程师"})
    elif role_track == "结构工程师":
        score += 11
        tags.append("结构方向对口")
        reasons.append({"kind": "pos", "text": "核心目标岗：结构工程师"})
    elif role_track == "IE/智能制造/调度":
        score += 13
        if not sched_hits:
            tags.append("工业工程相关")
        reasons.append({"kind": "pos", "text": "强延展方向：IE / 智能制造 / 排程"})
    else:
        score += 4

    # 4. Salary fit
    if salary_min_k >= 14.0:
        score += 11
        tags.append("高薪 ≥14k")
        reasons.append({"kind": "pos", "text": f"月薪下限 ≥14K（约 {salary_min_k:g}K 起）"})
    elif salary_min_k >= 12.0:
        score += 9
        tags.append("高薪 ≥12k")
        reasons.append({"kind": "pos", "text": f"月薪下限 ≥12K（约 {salary_min_k:g}K 起）"})
    elif salary_min_k >= 10.0:
        score += 6
        tags.append("月薪 ≥10k")
        reasons.append({"kind": "pos", "text": f"满足 ≥10K 薪资下限"})
    elif salary_min_k < 0:  # 面议
        score += 3
        reasons.append({"kind": "neutral", "text": f"薪资面议（{company_type}建议结合硕士谈薪）"})
    else:
        score -= 6
        reasons.append({"kind": "warn", "text": f"标明月薪下限低于 10K（{salary_min_k:g}K），保留但优先级靠后"})

    # 5. WLB fit
    if wlb_status == "confirmed_double":
        score += 9
        tags.append("明确双休")
        reasons.append({"kind": "pos", "text": "JD 明确注明双休 / 做五休二"})
    elif wlb_status == "risk":
        score -= 6
        reasons.append({"kind": "warn", "text": "JD 出现单休 / 大小周 / 倒班等，保留但优先级低于双休"})
    else:
        reasons.append({"kind": "neutral", "text": "未提及"})

    # 6. Master's degree preference
    edu_text = f"{education} {text}".lower()
    if any(k in edu_text for k in ("硕士", "研究生", "master")):
        score += 5
        tags.append("硕士契合")
        reasons.append({"kind": "pos", "text": "明确欢迎硕士/研究生学历"})

    # 7. CAD / Simulation tools bonus
    tool_hits = [t for t in ("solidworks", "creo", "catia", "ug", "ansys", "python", "matlab") if has_keyword(text, t)]
    if tool_hits:
        score += 4
        if len(tags) < 4:
            tags.append("工具栈匹配")
        reasons.append({"kind": "pos", "text": f"技能工具匹配：{' / '.join(t.upper() for t in tool_hits[:3])}"})

    score = max(15, min(98, score))
    return (score, tags[:4], reasons)


def compute_match(
    title: str,
    description: str,
    region: str,
    company_type: str,
    role_track: str,
    salary_min_k: float,
    salary_pass: int,
    wlb_status: str,
    education: str = "",
) -> Tuple[int, List[str]]:
    """Score 0-100 specifically for Mechanical M.S. + Workshop Scheduling profile."""
    score, tags, _ = compute_match_detail(
        title, description, region, company_type, role_track,
        salary_min_k, salary_pass, wlb_status, education,
    )
    return (score, tags)


def enrich_job(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Take raw scraped or manual job dict and return fully analyzed DB record."""
    title = clean_html_text(raw.get("title") or "")
    company = clean_html_text(raw.get("company") or "未知企业")
    source = raw.get("source") or "manual"
    description = clean_html_text(raw.get("description") or "")

    region, city = normalize_location(raw.get("location") or raw.get("city") or "")
    # If city wasn't in location field, try extracting from title/company
    if region == "其他":
        r2, c2 = normalize_location(f"{title} {company}")
        if r2 != "其他":
            region, city = r2, c2

    company_type = raw.get("company_type") or classify_company_type(
        company, source=source, raw_hint=raw.get("company_hint") or ""
    )
    role_track = raw.get("role_track") or classify_role_track(title, description)

    sal = parse_salary(
        salary_text=raw.get("salary_text") or "",
        min_wage=raw.get("min_wage") or 0,
        max_wage=raw.get("max_wage") or 0,
        months=raw.get("months") or 12,
        is_negotiable=bool(raw.get("is_negotiable")),
    )

    wlb_status, wlb_pos, risk_tags = analyze_wlb(description, company_type, title)
    education = (raw.get("education") or "未注明").strip() or "未注明"

    match_score, match_tags = compute_match(
        title=title,
        description=description,
        region=region,
        company_type=company_type,
        role_track=role_track,
        salary_min_k=sal["salary_min_k"],
        salary_pass=sal["salary_pass"],
        wlb_status=wlb_status,
        education=education,
    )

    external_id = str(raw.get("external_id") or "")
    job_id = make_job_id(source, external_id, company, title, city)
    dedup_key = make_dedup_key(company, title, city)

    return {
        "id": job_id,
        "dedup_key": dedup_key,
        "source": source,
        "source_label": raw.get("source_label") or source,
        "title": title,
        "company": company,
        "company_type": company_type,
        "region": region,
        "city": city,
        "role_track": role_track,
        "recruit_type": raw.get("recruit_type") or "全职",
        "salary_text": sal["salary_text"],
        "salary_min_k": sal["salary_min_k"],
        "salary_max_k": sal["salary_max_k"],
        "salary_pass": sal["salary_pass"],
        "wlb_status": wlb_status,
        "wlb_evidence": wlb_pos,
        "risk_tags": risk_tags,
        "education": education,
        "match_score": match_score,
        "match_tags": match_tags,
        "description": description,
        "apply_url": raw.get("apply_url") or "",
        "published_at": (raw.get("published_at") or "")[:10],
        "deadline_at": (raw.get("deadline_at") or "")[:10],
    }


def clean_html_text(text: str) -> str:
    """Normalize markup and nested entities while retaining technical comparisons."""
    s = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    for _ in range(3):
        if "&" not in s:
            break
        s = re.sub(r"&(?:#[xX][\da-fA-F]+|#\d+|[a-zA-Z]\w*);", lambda m: html.unescape(m[0]), s)
    s = re.sub(r"<\s*/?\s*(?:br|p|div|li|tr|h[1-6]|ul|ol|section)\b[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"</?[a-zA-Z][\w:-]*(?:\s+[^<>]*)?/?>", "", s)
    s = re.sub(r"[\u200b\u200c\ufeff\u00ad\u2060]", "", s)
    s = re.sub(r"[^\S\n]+", " ", s)
    return re.sub(r" *\n(?: *\n)* *", "\n", s).strip()


def education_from_text(text: str) -> str:
    if re.search(r"本科|学士|\bbachelor", text, re.I):
        return "本科及以上" if re.search(r"本科及以上|本科以上|学士及以上|硕士|master|or above", text, re.I) else "本科"
    if re.search(r"硕士|\bmaster['’s ]*(?:degree|in\b)", text, re.I):
        return "硕士"
    if re.search(r"博士(?!优先)|\bPh\.?D\b", text, re.I):
        return "博士"
    return "未注明"


@lru_cache(maxsize=1024)
def review_fields(title, company, source, description, education, company_type, region,
                  role_track, salary_min_k, salary_text, recruit_type):
    """Re-evaluate cached listings without modifying original text or tracking records."""
    title, company, desc = map(clean_html_text, (title, company, description))
    if source != "manual":
        role_track = classify_role_track(title, desc)
    if source in ("smartrecruiters", "beisen"):
        education = "博士" if "博士" in title else education_from_text(desc.split("【补充说明】")[0])
    status, evidence, risks = analyze_wlb(desc, company_type, title)
    passed = int(salary_min_k >= 10 or salary_text == "面议")
    score, tags, reasons = compute_match_detail(title, desc, region, company_type, role_track,
                                         salary_min_k, passed, status, education)
    if recruit_type == "校招" and not education.startswith("博士"):
        score = min(98, score + 7)
        reasons.insert(0, {"kind": "pos", "text": "2026/27 应届校招通道匹配"})
    return dict(title=title, company=company, description=desc, education=education,
                role_track=role_track, recruit_type=recruit_type, salary_pass=passed,
                match_score=score, match_tags=tags, match_reasons=reasons, wlb_status=status,
                wlb_evidence=evidence, risk_tags=risks)


def parse_pasted_jd(raw_text: str) -> Dict[str, Any]:
    """Smartly extract structured fields from arbitrary pasted JD text (Boss/WeChat/Official)."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    title = ""
    company = ""
    salary_text = ""
    location = ""
    education = education_from_text(raw_text)
    apply_url = ""

    url_match = re.search(r"https?://[^\s<>\"']+", raw_text)
    if url_match:
        apply_url = url_match.group(0)

    # Try labeled lines first
    for ln in lines[:12]:
        if not title and re.match(r"^(岗位|职位|招聘岗位|岗位名称)[:：]\s*(.+)", ln):
            title = re.sub(r"^(岗位|职位|招聘岗位|岗位名称)[:：]\s*", "", ln)
        elif not company and re.match(r"^(公司|企业|单位|招聘单位)[:：]\s*(.+)", ln):
            company = re.sub(r"^(公司|企业|单位|招聘单位)[:：]\s*", "", ln)
        elif not salary_text and re.match(r"^(薪资|待遇|薪酬|月薪|年薪)[:：]\s*(.+)", ln):
            salary_text = re.sub(r"^(薪资|待遇|薪酬|月薪|年薪)[:：]\s*", "", ln)
        elif not location and re.match(r"^(地点|城市|工作地点|工作城市)[:：]\s*(.+)", ln):
            location = re.sub(r"^(地点|城市|工作地点|工作城市)[:：]\s*", "", ln)

    if not title and lines:
        title = lines[0][:40]
    if not company:
        comp_m = re.search(r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}(?:有限公司|集团|研究院|研究所|科技|汽车|重工|电气|医疗|自动化))", raw_text)
        company = comp_m.group(1) if comp_m else (lines[1][:30] if len(lines) > 1 else "手动录入企业")
    if not salary_text:
        sal_m = re.search(
            r"(\d+(?:\.\d+)?\s*[-–—~至]\s*\d+(?:\.\d+)?\s*(?:[kK千]|[wW万](?:/年)?)(?:\s*[·*×x]\s*\d{2}薪)?|\d{4,5}\s*[-–—~至]\s*\d{4,5}\s*元?)",
            raw_text,
        )
        salary_text = sal_m.group(1) if sal_m else "面议"
    if not location:
        region, city = normalize_location(raw_text)
        location = city if region != "其他" else ""

    recruit_type = "校招" if any(k in raw_text for k in ("校招", "应届", "2026届", "2027届", "秋招", "春招")) else "全职"

    enriched = enrich_job(
        {
            "source": "manual",
            "source_label": "手动录入",
            "title": title,
            "company": company,
            "location": location,
            "salary_text": salary_text,
            "education": education,
            "recruit_type": recruit_type,
            "description": raw_text,
            "apply_url": apply_url,
        }
    )
    return enriched
