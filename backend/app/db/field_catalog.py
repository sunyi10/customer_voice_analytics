from __future__ import annotations


FIELD_GROUPS = {
    "基础信息": [
        ("ID", "id"),
        ("顾客声音日期", "data_date"),
        ("数据来源", "data_source"),
        ("声音渠道", "channel"),
        ("区域", "region"),
        ("门店编码", "store_code"),
        ("门店名称", "store_name"),
        ("业态", "business_type"),
        ("会员等级", "member_level"),
        ("来源ID", "source_id"),
    ],
    "声音内容与分类": [
        ("顾客声音内容", "content_text"),
        ("评价类型", "eval_type"),
        ("一级分类", "cat_level1"),
        ("二级分类", "cat_level2"),
        ("三级分类", "cat_level3"),
        ("评价标签", "eval_tags"),
        ("题目名称", "eval_title"),
        ("分数", "score"),
        ("声音内容状态", "content_status"),
        ("销售单号", "sale_order_no"),
    ],
    "订单与售后": [
        ("订单类型", "order_type"),
        ("订单渠道", "order_channel"),
        ("下单日期", "order_date"),
        ("售后单日期", "after_sale_date"),
        ("售后原因", "after_sale_reason"),
        ("售后单创建人工号", "after_sale_creator_id"),
        ("售后单创建人姓名", "after_sale_creator_name"),
        ("售后单创建人部门", "after_sale_creator_dept"),
    ],
    "商品信息": [
        ("商品条码", "product_barcode"),
        ("商品名称", "product_name"),
        ("经营中类编码", "biz_cat_mid_code"),
        ("经营中类名称", "biz_cat_mid_name"),
        ("经营小类编码", "biz_cat_sml_code"),
        ("经营小类名称", "biz_cat_sml_name"),
        ("商品中类编码", "prod_cat_mid_code"),
        ("商品中类名称", "prod_cat_mid_name"),
        ("商品小类编码", "prod_cat_sml_code"),
        ("商品小类名称", "prod_cat_sml_name"),
        ("供应商编码", "supplier_code"),
        ("供应商名称", "supplier_name"),
    ],
    "处理流程": [
        ("处理状态", "process_status"),
        ("处理结果", "process_result"),
        ("处理日期", "process_date"),
        ("最后操作人", "last_operator"),
        ("最后操作时间", "last_operate_time"),
        ("店铺名称", "shop_name"),
        ("商家类型", "merchant_type"),
        ("add_column", "add_column"),
    ],
}

SYSTEM_FIELDS = [system_field for items in FIELD_GROUPS.values() for _, system_field in items]
REQUIRED_FIELDS = ["data_date", "channel", "region", "store_name", "content_text"]
AI_FIELDS = ["ai_eval_type", "ai_cat_level1", "ai_cat_level2", "ai_cat_level3"]

