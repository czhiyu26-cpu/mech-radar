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
    "广东": ("广东", "广东"),
    "guangdong": ("广东", "广东"),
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
    "江苏": ("江苏", "江苏"),
    "jiangsu": ("江苏", "江苏"),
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
    "湖北": ("湖北", "湖北"),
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
    "河北": ("河北", "河北"), "石家庄": ("河北", "石家庄"), "唐山": ("河北", "唐山"),
    "保定": ("河北", "保定"), "廊坊": ("河北", "廊坊"), "秦皇岛": ("河北", "秦皇岛"),
    "山西": ("山西", "山西"), "太原": ("山西", "太原"), "大同": ("山西", "大同"),
    "内蒙古": ("内蒙古", "内蒙古"), "呼和浩特": ("内蒙古", "呼和浩特"),
    "包头": ("内蒙古", "包头"), "鄂尔多斯": ("内蒙古", "鄂尔多斯"),
    "辽宁": ("辽宁", "辽宁"), "沈阳": ("辽宁", "沈阳"), "大连": ("辽宁", "大连"),
    "鞍山": ("辽宁", "鞍山"),
    "吉林": ("吉林", "吉林"), "长春": ("吉林", "长春"),
    "黑龙江": ("黑龙江", "黑龙江"), "哈尔滨": ("黑龙江", "哈尔滨"),
    "大庆": ("黑龙江", "大庆"), "齐齐哈尔": ("黑龙江", "齐齐哈尔"),
    # 华东
    "浙江": ("浙江", "浙江"), "杭州": ("浙江", "杭州"), "hangzhou": ("浙江", "杭州"),
    "宁波": ("浙江", "宁波"), "温州": ("浙江", "温州"), "嘉兴": ("浙江", "嘉兴"),
    "绍兴": ("浙江", "绍兴"), "金华": ("浙江", "金华"), "台州": ("浙江", "台州"),
    "安徽": ("安徽", "安徽"), "合肥": ("安徽", "合肥"), "芜湖": ("安徽", "芜湖"),
    "蚌埠": ("安徽", "蚌埠"), "马鞍山": ("安徽", "马鞍山"),
    "福建": ("福建", "福建"), "福州": ("福建", "福州"), "厦门": ("福建", "厦门"),
    "泉州": ("福建", "泉州"),
    "江西": ("江西", "江西"), "南昌": ("江西", "南昌"), "九江": ("江西", "九江"),
    "赣州": ("江西", "赣州"),
    "山东": ("山东", "山东"), "济南": ("山东", "济南"), "青岛": ("山东", "青岛"),
    "qingdao": ("山东", "青岛"), "烟台": ("山东", "烟台"), "潍坊": ("山东", "潍坊"),
    "威海": ("山东", "威海"), "淄博": ("山东", "淄博"),
    # 华中/华南
    "河南": ("河南", "河南"), "郑州": ("河南", "郑州"), "洛阳": ("河南", "洛阳"),
    "新乡": ("河南", "新乡"),
    "湖南": ("湖南", "湖南"), "长沙": ("湖南", "长沙"), "株洲": ("湖南", "株洲"),
    "湘潭": ("湖南", "湘潭"),
    "广西": ("广西", "广西"), "南宁": ("广西", "南宁"), "柳州": ("广西", "柳州"),
    "桂林": ("广西", "桂林"),
    "海南": ("海南", "海南"), "海口": ("海南", "海口"), "三亚": ("海南", "三亚"),
    # 西南/西北
    "四川": ("四川", "四川"), "成都": ("四川", "成都"), "chengdu": ("四川", "成都"),
    "绵阳": ("四川", "绵阳"), "德阳": ("四川", "德阳"), "乐山": ("四川", "乐山"),
    "贵州": ("贵州", "贵州"), "贵阳": ("贵州", "贵阳"), "遵义": ("贵州", "遵义"),
    "云南": ("云南", "云南"), "昆明": ("云南", "昆明"), "曲靖": ("云南", "曲靖"),
    "西藏": ("西藏", "西藏"), "拉萨": ("西藏", "拉萨"),
    "陕西": ("陕西", "陕西"), "西安": ("陕西", "西安"), "xian": ("陕西", "西安"),
    "宝鸡": ("陕西", "宝鸡"), "咸阳": ("陕西", "咸阳"),
    "甘肃": ("甘肃", "甘肃"), "兰州": ("甘肃", "兰州"),
    "青海": ("青海", "青海"), "西宁": ("青海", "西宁"),
    "宁夏": ("宁夏", "宁夏"), "银川": ("宁夏", "银川"),
    "新疆": ("新疆", "新疆"), "乌鲁木齐": ("新疆", "乌鲁木齐"),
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


def normalize_location(raw_location: str) -> Tuple[str, str]:
    """Return (region, city_cn). Region is a province (湖北/广东/江苏/…), city is display-only."""
    if not raw_location:
        return ("其他", "全国/未标注")
    text = raw_location.strip()
    low = text.lower()
    # Prefer specific city matches first (excluding province names)
    province_keys = {
        "广东", "guangdong", "江苏", "jiangsu", "湖北", "河北", "山西", "内蒙古",
        "辽宁", "吉林", "黑龙江", "浙江", "安徽", "福建", "江西", "山东", "河南",
        "湖南", "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西", "甘肃",
        "青海", "宁夏", "新疆",
    }
    for key, (region, city_cn) in CITY_MAP.items():
        if key in province_keys:
            continue
        if key in low:
            return (region, city_cn)
    for key in province_keys:
        if key in low:
            return CITY_MAP[key]
    # Clean fallback
    cleaned = re.split(r"[,，;/、\s]+", text)[0][:12]
    if cleaned.endswith("市") and len(cleaned) >= 3:
        cleaned = cleaned[:-1]
    return ("其他", cleaned or "其他")


def canonical_city(raw_city: str) -> str:
    """Normalize city names such as 武汉市 -> 武汉 while keeping non-target cities."""
    s = (raw_city or "").strip()
    if not s:
        return "未注明"
    region, city = normalize_location(s)
    if region != "其他":
        return city
    if s.endswith("市") and len(s) >= 3:
        return s[:-1]
    return s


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
        return 15, ["要求博士"], [{"kind": "warn", "text": "岗位硬性要求博士学历"}]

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
        reasons.append({"kind": "neutral", "text": "休制未明写，可点击“查双休评价”核实"})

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
