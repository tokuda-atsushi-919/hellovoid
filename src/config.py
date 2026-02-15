JP_REPORT_CPI = "消費者物価指数"
JP_REPORT_WAGES = "毎月勤労統計調査"
JP_REPORT_HOUSEHOLD = "家計調査"
JP_REPORT_DIET = "国会会議録検索システム"

VOID_TOPIC_TO_REPORT = {
    "Prices": JP_REPORT_CPI,
    "Wages": JP_REPORT_WAGES,
    "Household": JP_REPORT_HOUSEHOLD,
    "Parliament": JP_REPORT_DIET,
}

VOID_TOPIC_HINTS = {
    "Prices": ["物価", "インフレ", "値上げ", "価格"],
    "Wages": ["賃金", "給与", "給料", "所得"],
    "Household": ["家計", "生活費", "家賃", "光熱費"],
}

VOID_WORSE_DIRECTION = {
    "Prices": "higher_is_worse",
    "Wages": "lower_is_worse",
    "Household": "higher_is_worse",
}
