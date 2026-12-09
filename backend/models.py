from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base
from timeutil import now_shanghai


class SrmOrder(Base):
    """订单跟踪明细行（purchaseNo + purchaseSeq + purchasePhaseSeq）"""

    __tablename__ = "srm_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    purchase_seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    purchase_phase_seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    workorder_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # 历史字段：内部工单号已停用，不再自动生成；列保留兼容旧数据
    internal_wo_no: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, unique=True, index=True)
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    product_goods_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    product_spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    batch_pur_qty: Mapped[float] = mapped_column(Float, default=0)
    delivery_qty: Mapped[float] = mapped_column(Float, default=0)
    receive_qty: Mapped[float] = mapped_column(Float, default=0)
    un_delivery_qty: Mapped[float] = mapped_column(Float, default=0)
    un_receive_qty: Mapped[float] = mapped_column(Float, default=0)
    output_qty: Mapped[float] = mapped_column(Float, default=0)
    collected_sets_qty: Mapped[float] = mapped_column(Float, default=0)
    doc_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    purchase_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    expect_arrival_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    order_type_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tax_amount: Mapped[float] = mapped_column(Float, default=0)
    no_tax_amount: Mapped[float] = mapped_column(Float, default=0)
    sum_tax_amount: Mapped[float] = mapped_column(Float, default=0)
    sum_no_tax_amount: Mapped[float] = mapped_column(Float, default=0)
    srm_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    srm_status_name: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    data_source: Mapped[str] = mapped_column(String(64), default="订单跟踪")
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), default="客户A")
    customer_id: Mapped[str] = mapped_column(String(64), default="feilisi", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    customer_kitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    is_controlled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # processing=加工订单；expense=费用订单（钢网/治具/测试工装等）
    biz_kind: Mapped[str] = mapped_column(String(16), default="processing", index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class InternalWoDailySeq(Base):
    """内部工单号按自然日（上海）流水"""

    __tablename__ = "internal_wo_daily_seq"

    day: Mapped[str] = mapped_column(String(8), primary_key=True)  # YYMMDD
    last_seq: Mapped[int] = mapped_column(Integer, default=0)


class OrderScan(Base):
    """包装扫码记录（每片 PCBA 唯一条码）"""

    __tablename__ = "order_scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    barcode: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    code_type: Mapped[str] = mapped_column(String(16), default="unknown")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    shipment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    box_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=now_shanghai, index=True)
    shipped_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class LegacyPackingScan(Base):
    """旧站 wang123 已包装冷表（全量保留，供对账/重挂）。"""

    __tablename__ = "legacy_packing_scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    remote_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, unique=True, index=True)
    barcode: Mapped[str] = mapped_column(String(128), default="", index=True)
    barcode_norm: Mapped[str] = mapped_column(String(128), default="", index=True)
    order_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    product_code: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    package_no: Mapped[str] = mapped_column(String(128), default="")
    package_status: Mapped[str] = mapped_column(String(16), default="")
    package_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    remote_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    match_status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    synced_to_scans: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ShipmentSlip(Base):
    """多订单合并送货单（一张打印单可含多个订单行出库）。"""

    __tablename__ = "shipment_slips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slip_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    ship_date: Mapped[str] = mapped_column(String(32))
    logistics: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    total_qty: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Shipment(Base):
    """本地发货单（单订单行出库；可挂到合并送货单 slip_id）"""

    __tablename__ = "shipments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shipment_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    slip_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    ship_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    product_goods_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    qty: Mapped[int] = mapped_column(Integer, default=0)
    ship_date: Mapped[str] = mapped_column(String(32))
    box_count: Mapped[int] = mapped_column(Integer, default=1)
    qty_per_box: Mapped[int] = mapped_column(Integer, default=1)
    logistics: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # pending=待审核(未计入已发); approved=已确认已发货
    approval_status: Mapped[str] = mapped_column(String(16), default="approved", index=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ShipmentBox(Base):
    """发货箱：一箱绑定本箱板码，箱号二维码可追溯。"""

    __tablename__ = "shipment_boxes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    box_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    shipment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    slip_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="")
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    product_goods_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    box_index: Mapped[int] = mapped_column(Integer, default=1)
    box_count: Mapped[int] = mapped_column(Integer, default=1)
    qty: Mapped[int] = mapped_column(Integer, default=0)
    qty_target: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="sealed", index=True)
    pack_mode: Mapped[str] = mapped_column(String(16), default="ship")
    ship_date: Mapped[str] = mapped_column(String(32), default="")
    label_printed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    label_printed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SrmReconciliation(Base):
    """对账明细（发票/账单）"""

    __tablename__ = "srm_reconciliation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    record_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    record_type: Mapped[str] = mapped_column(String(32), default="invoice")
    record_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    tax_amount: Mapped[float] = mapped_column(Float, default=0)
    no_tax_amount: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    status_name: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SyncLog(Base):
    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    orders_synced: Mapped[int] = mapped_column(Integer, default=0)
    new_orders_count: Mapped[int] = mapped_column(Integer, default=0)
    new_orders_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kitting_alert_count: Mapped[int] = mapped_column(Integer, default=0)
    kitting_alert_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class ReceiveQtySnapshot(Base):
    """每日收货累计快照（用于推算日增量 / 月度收货）"""

    __tablename__ = "receive_qty_snapshots"
    __table_args__ = (UniqueConstraint("snap_date", "line_key", name="uq_receive_snap_date_line"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snap_date: Mapped[str] = mapped_column(String(10), index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    receive_qty: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OrderProgressStationSnapshot(Base):
    """订单进度工序列数量快照：列表首屏只读，扫码/推送事件回写。"""

    __tablename__ = "order_progress_station_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    aoi_test_qty: Mapped[int] = mapped_column(Integer, default=0)
    aoi_t_qty: Mapped[int] = mapped_column(Integer, default=0)
    aoi_b_qty: Mapped[int] = mapped_column(Integer, default=0)
    prep_qty: Mapped[int] = mapped_column(Integer, default=0)
    plugin_qty: Mapped[int] = mapped_column(Integer, default=0)
    pre_oven_aoi_qty: Mapped[int] = mapped_column(Integer, default=0)
    post_oven_aoi_qty: Mapped[int] = mapped_column(Integer, default=0)
    post_solder_qty: Mapped[int] = mapped_column(Integer, default=0)
    ict_test_qty: Mapped[int] = mapped_column(Integer, default=0)
    burn_qty: Mapped[int] = mapped_column(Integer, default=0)
    ate_test_qty: Mapped[int] = mapped_column(Integer, default=0)
    coating_load_qty: Mapped[int] = mapped_column(Integer, default=0)
    coating_qty: Mapped[int] = mapped_column(Integer, default=0)
    qa_qty: Mapped[int] = mapped_column(Integer, default=0)
    packing_qty: Mapped[int] = mapped_column(Integer, default=0)
    assy_qty: Mapped[int] = mapped_column(Integer, default=0)
    assy_fct_qty: Mapped[int] = mapped_column(Integer, default=0)
    assy_aging_qty: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReceiveQtyEvent(Base):
    """带日期的收货事件（看板月度对比底层数据）"""

    __tablename__ = "receive_qty_events"
    __table_args__ = (UniqueConstraint("source_key", name="uq_receive_event_source_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    event_date: Mapped[str] = mapped_column(String(10), index=True)
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    product_goods_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(32), default="")
    source_key: Mapped[str] = mapped_column(String(256), index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OrderLinePrice(Base):
    """订单行含税单价缓存：结案/删除后仍可供出货金额汇总。"""

    __tablename__ = "order_line_prices"
    __table_args__ = (UniqueConstraint("line_key", name="uq_order_line_price_line_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    product_goods_no: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    tax_amount: Mapped[float] = mapped_column(Float, default=0)
    batch_pur_qty: Mapped[float] = mapped_column(Float, default=0)
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(64), default="")
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16), default="dept", index=True)
    department: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    # JSON：{"pages":["orders-list",...]}；空=按角色默认
    module_perms: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserUiPref(Base):
    """按账号持久化的 UI 偏好（表格列序/列宽等）。"""

    __tablename__ = "user_ui_prefs"
    __table_args__ = (UniqueConstraint("user_id", "pref_key", name="uq_user_ui_prefs_user_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    pref_key: Mapped[str] = mapped_column(String(128), index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrEmployee(Base):
    """人事员工档案（共享盘花名册 + 系统手工维护）"""

    __tablename__ = "hr_employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="", index=True)
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    id_card: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    age: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    age_band: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    hire_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    tenure_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tenure_band: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    department: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    position: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    work_team: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)  # 班组
    work_line: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)  # 线体
    education: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # 系统手工字段（共享盘同步不覆盖）
    hire_grade: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)  # 入职评审：A/B/C/D
    leave_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    leave_reason: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    lives_in_dorm: Mapped[bool] = mapped_column(Boolean, default=False)
    dorm_room: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="roster")  # roster | manual
    status_locked: Mapped[bool] = mapped_column(Boolean, default=False)  # 手工改在职状态后，同步不改 is_active
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    photo_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)  # 一寸照，相对 static


class HrLeaveRecord(Base):
    """员工请假记录"""

    __tablename__ = "hr_leave_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[int] = mapped_column(Integer, index=True)
    employee_no: Mapped[str] = mapped_column(String(32), index=True, default="")
    employee_name: Mapped[str] = mapped_column(String(64), default="")
    leave_type: Mapped[str] = mapped_column(String(32), default="事假", index=True)
    start_date: Mapped[str] = mapped_column(String(16), index=True)
    end_date: Mapped[str] = mapped_column(String(16), index=True)
    days: Mapped[float] = mapped_column(Float, default=1)
    reason: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="approved", index=True)  # approved|cancelled
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WarehouseMaterial(Base):
    """客户 + 物料编码 唯一库存"""

    __tablename__ = "warehouse_materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    qty: Mapped[float] = mapped_column(Float, default=0)
    locked_qty: Mapped[float] = mapped_column(Float, default=0)
    excel_count_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    excel_in_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    excel_demand_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    excel_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MaterialMountProfile(Base):
    """物料贴装主数据（料号级 SMT/DIP/ASSY/N/A；internal_code 空=全局，非空=客户专属）"""

    __tablename__ = "material_mount_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    internal_code: Mapped[str] = mapped_column(String(16), default="", index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    mount_type: Mapped[str] = mapped_column(String(8), default="")
    mount_side: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockInRecord(Base):
    """来料/入库记录"""

    __tablename__ = "stock_in_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), index=True)
    material_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    material_code: Mapped[str] = mapped_column(String(128))
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(24), default="manual", index=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    giver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receiver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    min_pack_no: Mapped[str] = mapped_column(String(128), default="")
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # pending=待审核（未加库存）；approved=已审核入账；rejected=已驳回
    status: Mapped[str] = mapped_column(String(24), default="approved", index=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class StockIssue(Base):
    """发料/领料单"""

    __tablename__ = "stock_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    material_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    material_code: Mapped[str] = mapped_column(String(128))
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    department: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending_confirm", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class StockReturn(Base):
    """退料单"""

    __tablename__ = "stock_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    material_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    material_code: Mapped[str] = mapped_column(String(128))
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    department: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending_warehouse", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    applicant: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class StockLedger(Base):
    """库存流水"""

    __tablename__ = "stock_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    material_code: Mapped[str] = mapped_column(String(128))
    movement_type: Mapped[str] = mapped_column(String(24), index=True)
    qty_delta: Mapped[float] = mapped_column(Float, default=0)
    qty_after: Mapped[float] = mapped_column(Float, default=0)
    ref_no: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    department: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    giver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receiver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class WarehouseMovement(Base):
    """共享盘 / 系统物料进出账明细（含按订单发料）"""

    __tablename__ = "warehouse_movements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    movement_type: Mapped[str] = mapped_column(String(24), index=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    qty: Mapped[float] = mapped_column(Float, default=0)
    qty_delta: Mapped[float] = mapped_column(Float, default=0)
    order_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    product_model: Mapped[str] = mapped_column(String(128), default="", index=True)
    order_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    process: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    doc_date: Mapped[str] = mapped_column(String(32), default="", index=True)
    ref_no: Mapped[str] = mapped_column(String(64), default="")
    source: Mapped[str] = mapped_column(String(24), default="excel_sync", index=True)
    source_file: Mapped[str] = mapped_column(String(512), default="")
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    giver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receiver: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class WarehouseWorkbookSnapshot(Base):
    """客户进销表 workbook 归档元数据"""

    __tablename__ = "warehouse_workbook_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    source_file: Mapped[str] = mapped_column(String(512), default="")
    file_name: Mapped[str] = mapped_column(String(256), default="")
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sheet_names: Mapped[str] = mapped_column(Text, default="[]")
    sheet_count: Mapped[int] = mapped_column(Integer, default=0)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class WarehouseSheetSnapshot(Base):
    """进销表单个 sheet 全量单元格 JSON"""

    __tablename__ = "warehouse_sheet_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    source_file: Mapped[str] = mapped_column(String(512), default="")
    sheet_name: Mapped[str] = mapped_column(String(128), index=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    col_count: Mapped[int] = mapped_column(Integer, default=0)
    data_json: Mapped[str] = mapped_column(Text, default="[]")
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExcelImportLog(Base):
    __tablename__ = "excel_import_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_file: Mapped[str] = mapped_column(String(512))
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    rows_imported: Mapped[int] = mapped_column(Integer, default=0)
    rows_updated: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="success")
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BomModel(Base):
    """工程 BOM：内部代码 + 机型料号 + 采购订单号（订单专属；purchase_no 空为历史机型级）"""

    __tablename__ = "bom_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    # 最近关联销售单号（销售同步回填，列表展示用）
    ref_so_nos: Mapped[str] = mapped_column(String(256), default="")
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    # board=单板物料 BOM / assembly=组装资料（成品订单）
    bom_kind: Mapped[str] = mapped_column(String(16), default="board", index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    model_spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    folder_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    source_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    # BOM 内容指纹：同版本（明细一致）可跨订单同步坐标/Gerber
    content_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    mount_profile_override: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    # 工程资料审核：pending_import / pending_review / approved / rejected
    eng_review_status: Mapped[str] = mapped_column(String(24), default="pending_import", index=True)
    eng_review_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    eng_submitter: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    eng_submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    eng_reviewed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    eng_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BomImportMap(Base):
    """客户 BOM 表头列对应。同一客户、同一表头下次直接套用。"""

    __tablename__ = "bom_import_maps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_key: Mapped[str] = mapped_column(String(128), default="*", index=True)
    header_sig: Mapped[str] = mapped_column(String(64), default="", index=True)
    mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EngReviewInbox(Base):
    """工程资料待审推送（导入后自动写入，审核员可见）"""

    __tablename__ = "eng_review_inbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[int] = mapped_column(Integer, index=True)
    internal_code: Mapped[str] = mapped_column(String(16), default="")
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="")
    event_type: Mapped[str] = mapped_column(String(32), default="submit")  # submit / resubmit
    summary: Mapped[str] = mapped_column(String(512), default="")
    submitter: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="unread", index=True)  # unread / read / done
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class EngOrderHide(Base):
    """工程资料侧「删除订单」：从目录隐藏，不删 SRM 在制单。"""

    __tablename__ = "eng_order_hides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="")
    model_code_norm: Mapped[str] = mapped_column(String(128), default="", index=True)
    hidden_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EngIssuePrintLog(Base):
    """工程发料单打印记录（开发补齐模型，完整逻辑见 eng_issue_print_service）。"""

    __tablename__ = "eng_issue_print_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="")
    line_key: Mapped[str] = mapped_column(String(128), default="")
    printed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BomLine(Base):
    """BOM 明细行"""

    __tablename__ = "bom_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[int] = mapped_column(Integer, index=True)
    seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    qty_per: Mapped[float] = mapped_column(Float, default=1)
    position: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    process: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    source: Mapped[str] = mapped_column(String(24), default="import")
    control_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    control_prev_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class MaterialControl(Base):
    """替代料管制单头：按销售订单号隔离，一单只服务一个销售订单。"""

    __tablename__ = "material_controls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_no: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # 销售订单号（主隔离键）；确认改 BOM 只作用本 so_no
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    model_code: Mapped[str] = mapped_column(String(512), default="", index=True)  # 机型汇总展示
    control_type: Mapped[str] = mapped_column(String(64), default="PCBA管制")
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ecn_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    attachment_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    attachment_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancelled_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MaterialControlGroup(Base):
    """管制单主件（机型）分组"""

    __tablename__ = "material_control_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_id: Mapped[int] = mapped_column(Integer, index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)  # 主件编码
    model_name: Mapped[str] = mapped_column(String(256), default="")  # 主件描述
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class MaterialControlOrder(Base):
    """管制单关联销售订单（归属某主件分组；purchase_no 存 so_no）"""

    __tablename__ = "material_control_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_id: Mapped[int] = mapped_column(Integer, index=True)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    # 订单数量；与各换料行的本批管制数量不同
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    # 合计管制套数（各换料行 control_qty 之和，便于列表展示）
    control_qty: Mapped[float] = mapped_column(Float, default=0)


class MaterialControlChange(Base):
    """替代料明细：被替代料 → 替代料"""

    __tablename__ = "material_control_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    control_id: Mapped[int] = mapped_column(Integer, index=True)
    group_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # 本批从订单中抽出的管制套数（如三行各 500）
    control_qty: Mapped[float] = mapped_column(Float, default=0)
    remove_code: Mapped[str] = mapped_column(String(128), default="")  # 被替代料编码
    remove_name: Mapped[str] = mapped_column(String(256), default="")  # 被替代料描述
    remove_qty: Mapped[float] = mapped_column(Float, default=0)
    remove_refdes: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    add_code: Mapped[str] = mapped_column(String(128), default="")  # 替代料编码
    add_name: Mapped[str] = mapped_column(String(256), default="")  # 替代料描述
    add_qty: Mapped[float] = mapped_column(Float, default=0)
    add_refdes: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)


class SubstitutionRule(Base):
    """客户替代料规则（按 customer_id 隔离，人工导入）"""

    __tablename__ = "substitution_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    comp_code: Mapped[str] = mapped_column(String(64), index=True)
    comp_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    comp_spec: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    comp_unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    comp_unit_small: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    comp_attr: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    parent_code: Mapped[str] = mapped_column(String(64), index=True, default="")
    parent_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    parent_spec: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    parent_unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    parent_unit_small: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    parent_attr: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # 采购订单号：空=机型/客户级；非空=仅该订单生效
    purchase_no: Mapped[str] = mapped_column(String(64), index=True, default="")
    relation_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sub_code: Mapped[str] = mapped_column(String(64), index=True, default="")
    sub_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    sub_spec: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sub_unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    sub_unit_small: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    sub_attr: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sub_order: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    effective_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    expiry_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # confirmed=已确认可同步发料/BOM；pending=待人工确认替代料
    confirm_status: Mapped[str] = mapped_column(String(16), index=True, default="confirmed")
    source_type: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    import_batch_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class YonglianSubSheet(Base):
    """客户C订单物料替代/发料明细单（对齐客户传图版式）"""

    __tablename__ = "yonglian_sub_sheets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True, default="yonglian")
    internal_code: Mapped[str] = mapped_column(String(16), default="A067")
    model_code: Mapped[str] = mapped_column(String(128), index=True, default="")
    purchase_no: Mapped[str] = mapped_column(String(64), index=True, default="")
    order_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    process: Mapped[str] = mapped_column(String(16), default="SMT")
    fixture_note: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source_type: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    lines: Mapped[list["YonglianSubSheetLine"]] = relationship(
        "YonglianSubSheetLine",
        back_populates="sheet",
        cascade="all, delete-orphan",
    )


class YonglianSubSheetLine(Base):
    """客户C替代明细行（序号/贴装/面别/元件品号/…/需求/发料/退料）"""

    __tablename__ = "yonglian_sub_sheet_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sheet_id: Mapped[int] = mapped_column(Integer, ForeignKey("yonglian_sub_sheets.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    mount_type: Mapped[str] = mapped_column(String(16), default="SMT")
    mount_side: Mapped[str] = mapped_column(String(16), default="")
    material_code: Mapped[str] = mapped_column(String(64), index=True, default="")
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    qty_per: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    required_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    issue_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    sheet: Mapped[Optional["YonglianSubSheet"]] = relationship("YonglianSubSheet", back_populates="lines")


class ModelProcessRoute(Base):
    """机型工序对照（工艺明细 + 手工勾选）"""

    __tablename__ = "model_process_routes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    raw_process: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    steps_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ModelProcessFlow(Base):
    """机型工艺流程图（工程主数据；按料号唯一，扫码闸门只认料号）"""

    __tablename__ = "model_process_flows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    steps_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ModelToolingEntry(Base):
    """机型工装登记（钢网 / 波峰治具 / ICT·FCT 测试工装）"""

    __tablename__ = "model_tooling_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    tool_type: Mapped[str] = mapped_column(String(24), index=True)
    tool_code: Mapped[str] = mapped_column(String(128), default="")
    version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    qty: Mapped[int] = mapped_column(Integer, default=1)
    stored_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PcbPlacementFile(Base):
    """PCB 贴片坐标文件（机型级或订单级；客户A按 purchase_no 隔离）"""

    __tablename__ = "pcb_placement_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    board_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    folder_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source_file: Mapped[str] = mapped_column(String(512))
    source_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_format: Mapped[str] = mapped_column(String(32), default="unknown")
    units: Mapped[str] = mapped_column(String(8), default="mm")
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(16), default="share")
    audit_status: Mapped[str] = mapped_column(String(16), default="pending")
    audit_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PcbPlacementLine(Base):
    """贴片坐标明细（位号级）"""

    __tablename__ = "pcb_placement_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    placement_file_id: Mapped[int] = mapped_column(Integer, index=True)
    refdes: Mapped[str] = mapped_column(String(32), index=True)
    comment: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    footprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    layer: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    mid_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mid_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pad_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pad_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rotation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    skip: Mapped[bool] = mapped_column(Boolean, default=False)
    material_hint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class PcbRefmapFile(Base):
    """位号图 / 装配图 PDF（机型级或订单级）"""

    __tablename__ = "pcb_refmap_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    folder_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    file_name: Mapped[str] = mapped_column(String(256), default="")
    source_path: Mapped[str] = mapped_column(String(512), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    source_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    audit_status: Mapped[str] = mapped_column(String(16), default="pending")
    audit_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PcbGerberPackage(Base):
    """Gerber 资料包（机型级或订单级）"""

    __tablename__ = "pcb_gerber_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    internal_code: Mapped[str] = mapped_column(String(16), index=True)
    model_code: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    package_name: Mapped[str] = mapped_column(String(256))
    folder_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source_path: Mapped[str] = mapped_column(String(512))
    files_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    source_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="share")
    audit_status: Mapped[str] = mapped_column(String(16), default="pending")
    audit_message: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class QuoteOrder(Base):
    """成本报价 / 对外报价（阶段1可挂询价单）"""

    __tablename__ = "quote_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quote_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    product_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)  # draft/calculated/confirmed/void
    batch_qty: Mapped[float] = mapped_column(Float, default=0)
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    tooling_total: Mapped[float] = mapped_column(Float, default=0)
    engineering_fee: Mapped[float] = mapped_column(Float, default=0)
    grand_total: Mapped[float] = mapped_column(Float, default=0)
    source_filename: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # 阶段1：挂询价 / 供应商成本备注 / 对外卖价
    inquiry_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    quote_kind: Mapped[str] = mapped_column(String(16), default="cost")  # cost / customer
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    supplier_cost: Mapped[float] = mapped_column(Float, default=0)
    sell_price: Mapped[float] = mapped_column(Float, default=0)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class QuoteBomLine(Base):
    """报价 BOM 快照（与工程 BomLine 无关）"""

    __tablename__ = "quote_bom_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quote_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    qty_per: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    position: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    package: Mapped[str] = mapped_column(String(32), default="")
    bucket: Mapped[str] = mapped_column(String(32), default="")  # chip1/chip2/ic/bigpad/dip/skip
    ic_amount: Mapped[float] = mapped_column(Float, default=0)  # P列
    dip_points: Mapped[float] = mapped_column(Float, default=0)  # Q列
    calc_points: Mapped[float] = mapped_column(Float, default=0)
    calc_amount: Mapped[float] = mapped_column(Float, default=0)


class QuoteCostLine(Base):
    """报价费用明细（对应加工报价模版工艺行）"""

    __tablename__ = "quote_cost_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    quote_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    section: Mapped[str] = mapped_column(String(32), default="")  # smt/dip/pre/post/tooling/summary
    item_key: Mapped[str] = mapped_column(String(64), default="")
    item_name: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    points: Mapped[float] = mapped_column(Float, default=0)
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    note: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    editable: Mapped[bool] = mapped_column(Boolean, default=False)


class ProductionSchedule(Base):
    """SMT/DIP 排产行（计划员全编辑；对齐现场 Excel 日排产板）"""

    __tablename__ = "production_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_type: Mapped[str] = mapped_column(String(8), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    line_name: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    internal_code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    model_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    process: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    pick_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    std_uph: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dispatch_ok: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_status: Mapped[str] = mapped_column(String(24), default="unknown")
    # JSON: {"2026-11-19": 300, "2026-11-20": 200} —— 对齐 Excel 日期列产量
    daily_plan: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    schedule_status: Mapped[str] = mapped_column(String(24), default="planned")
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PmcScheduleTask(Base):
    """PMC 生产指挥台任务：销售订单行 × 工序段（SMT/DIP/…）挂到线体后的调度单元。"""

    __tablename__ = "pmc_schedule_tasks"
    __table_args__ = (
        UniqueConstraint("so_line_id", "stage", name="uq_pmc_task_so_line_stage"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # pool / scheduled / released / running / done / hold
    status: Mapped[str] = mapped_column(String(24), default="pool", index=True)
    # smt / dip / test / coating / assy
    stage: Mapped[str] = mapped_column(String(16), default="smt", index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)

    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    external_po_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")

    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    process_text: Mapped[str] = mapped_column(String(256), default="")
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(32), default="")
    pick_date: Mapped[str] = mapped_column(String(32), default="")

    line_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    line_name: Mapped[str] = mapped_column(String(64), default="")
    std_uph: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # SMT 双面标产（块/H）；std_uph 仍保留为整板有效标产（兼容旧看板）
    std_uph_t: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    std_uph_b: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dispatch_ok: Mapped[str] = mapped_column(String(16), default="")
    material_status: Mapped[str] = mapped_column(String(24), default="unknown")
    # JSON {"YYYY-MM-DD": qty} 或 {"YYYY-MM-DD|08": qty} 小时槽
    day_qty_json: Mapped[str] = mapped_column(Text, default="")

    mo_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    mo_no: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PmcAutoEvent(Base):
    """生产指挥台自动处理履历 / 异常队列。"""

    __tablename__ = "pmc_auto_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # ok / skip / error / resolved
    status: Mapped[str] = mapped_column(String(16), default="ok", index=True)
    # sort / lock / release / skip_shortage / skip_hold / error / tick
    action: Mapped[str] = mapped_column(String(32), default="", index=True)
    tick_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    task_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    mo_no: Mapped[str] = mapped_column(String(64), default="")
    stage: Mapped[str] = mapped_column(String(16), default="")
    line_no: Mapped[str] = mapped_column(String(64), default="")
    message: Mapped[str] = mapped_column(String(512), default="")
    detail_json: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(64), default="")
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class PmcClearanceItem(Base):
    """PMC 订单清尾：一单一料（销售行）一交接站的差额主档。"""

    __tablename__ = "pmc_clearance_items"
    __table_args__ = (
        UniqueConstraint(
            "purchase_no",
            "model_code",
            "from_station",
            "to_station",
            "line_key",
            name="uq_pmc_clearance_pn_model_edge_line",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    # 销售行键：同单同料多行按数量拆开；旧数据可为空串
    line_key: Mapped[str] = mapped_column(String(128), default="", index=True)
    from_station: Mapped[str] = mapped_column(String(32), default="", index=True)
    to_station: Mapped[str] = mapped_column(String(32), default="", index=True)
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    universe_qty: Mapped[int] = mapped_column(Integer, default=0)
    passed_qty: Mapped[int] = mapped_column(Integer, default=0)
    remain_qty: Mapped[int] = mapped_column(Integer, default=0)
    # open / done / closed
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    overdue_count: Mapped[int] = mapped_column(Integer, default=0, index=True)
    current_round: Mapped[int] = mapped_column(Integer, default=1)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    owner_user: Mapped[str] = mapped_column(String(64), default="", index=True)
    owner_dept: Mapped[str] = mapped_column(String(64), default="")
    # l1 / l2 / l3
    escalation_level: Mapped[str] = mapped_column(String(8), default="l1", index=True)
    first_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    refreshed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    refresh_batch_id: Mapped[str] = mapped_column(String(36), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PmcClearanceRound(Base):
    """清尾每一轮期限留档（1=默认3天，2/3=开会设定）。"""

    __tablename__ = "pmc_clearance_rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(Integer, index=True)
    round_no: Mapped[int] = mapped_column(Integer, default=1, index=True)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    owner_user: Mapped[str] = mapped_column(String(64), default="")
    set_by: Mapped[str] = mapped_column(String(64), default="")
    set_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    note: Mapped[str] = mapped_column(String(256), default="")
    # pending / cleared / overdue
    result: Mapped[str] = mapped_column(String(16), default="pending", index=True)


class PmcClearanceBarcode(Base):
    """清尾差额板码快照（刷新时替换 open 项清单；闭环保留最后一版）。"""

    __tablename__ = "pmc_clearance_barcodes"
    __table_args__ = (
        UniqueConstraint("item_id", "barcode", name="uq_pmc_clearance_item_barcode"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(Integer, index=True)
    barcode: Mapped[str] = mapped_column(String(128), default="", index=True)
    refresh_batch_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class McShortageNotice(Base):
    """MC 欠料通知：欠料下达后进入 MC 工作台跟进。"""

    __tablename__ = "mc_shortage_notices"
    __table_args__ = (
        UniqueConstraint("so_line_id", "mo_id", name="uq_mc_shortage_so_line_mo"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # open / following / closed
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)

    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    external_po_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")

    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(32), default="")

    mo_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    mo_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    plan_no: Mapped[str] = mapped_column(String(64), default="")
    task_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)

    shortage_count: Mapped[int] = mapped_column(Integer, default=0)
    shortage_summary: Mapped[str] = mapped_column(String(512), default="")
    # JSON：缺料元件明细 [{material_code, material_name, need_qty, available_qty, shortage_qty, stock_location_label, ...}]
    shortage_detail_json: Mapped[str] = mapped_column(Text, default="")
    kit_status: Mapped[str] = mapped_column(String(24), default="")
    kit_status_label: Mapped[str] = mapped_column(String(32), default="")
    lock_no: Mapped[str] = mapped_column(String(64), default="")
    # JSON 履历 [{at, by, action, note}]
    events_json: Mapped[str] = mapped_column(Text, default="")

    released_by: Mapped[str] = mapped_column(String(64), default="")
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    follow_by: Mapped[str] = mapped_column(String(64), default="")
    follow_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    follow_note: Mapped[str] = mapped_column(String(256), default="")
    closed_by: Mapped[str] = mapped_column(String(64), default="")
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    close_reason: Mapped[str] = mapped_column(String(256), default="")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductionMasterPlan(Base):
    """生产主计划：客户/订单/机型/交期/上线日等（与扫码无关）"""

    __tablename__ = "production_master_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    customer_due_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    material_prep_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    smt_online_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    dip_online_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    order_status: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LaserBatch(Base):
    """镭雕/贴码登记：流水段 → 采购订单号。

    客户A：D0 镭雕（laser_date + model_mid/ver + seq）
    客户B：人工贴码（barcode_prefix 12 位 + seq）
    """

    __tablename__ = "laser_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), default="feilisi", index=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    laser_date: Mapped[str] = mapped_column(String(8), index=True)  # YYMMDD；客户B用打印日期
    model_code: Mapped[str] = mapped_column(String(64), index=True)
    model_mid: Mapped[str] = mapped_column(String(16), index=True)
    model_ver: Mapped[str] = mapped_column(String(8), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), index=True)
    order_qty: Mapped[float] = mapped_column(Float, default=0)
    seq_from: Mapped[int] = mapped_column(Integer)
    seq_to: Mapped[int] = mapped_column(Integer)
    # 贴码/打印登记前缀（恩玖约 12 位；资材打印可能更长）
    barcode_prefix: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="manual")
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AoiBoardResult(Base):
    """AOI 单板测试结果（按条码唯一，可归属采购单）"""

    __tablename__ = "aoi_board_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    model_mid: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    model_ver: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    laser_date: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, index=True)
    seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    product_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    side: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="UNKNOWN", index=True)
    ori_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    manual_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    line_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    site_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    operator_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    operator_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prod_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    program_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    main_pcb_seq: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    part_sn: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    track_name: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    company_no: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    point_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    bad_point_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    begin_time: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    end_time: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_datetime: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    aoi_remark: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # 机台 CSV 缺陷明细摘要（位号:现象），供品质维修改判展示
    defect_summary: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    defect_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AoiSyncFile(Base):
    """已处理的 AOI 源文件（按机台 + 文件名去重）"""

    __tablename__ = "aoi_sync_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    filename: Mapped[str] = mapped_column(String(256), index=True)
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreOvenAoiBoardResult(Base):
    """炉前 AOI（mes_data）单板结果：同步挂单；后焊扫码卡控前置。"""

    __tablename__ = "pre_oven_aoi_board_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    model_mid: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    model_ver: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    laser_date: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, index=True)
    seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    product_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    side: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="UNKNOWN", index=True)
    fail_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreOvenAoiSyncFile(Base):
    """炉前 AOI 已处理源文件去重。"""

    __tablename__ = "pre_oven_aoi_sync_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), default="pre-oven-aoi", index=True)
    filename: Mapped[str] = mapped_column(String(256), index=True)
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreOvenAoiQcRecord(Base):
    """炉前 AOI 产线复判 / 品质改判审计（独立于扫码写入路径）。"""

    __tablename__ = "pre_oven_aoi_qc_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(16), index=True)  # line_pass | line_fail | qc_pass
    prev_result: Mapped[str] = mapped_column(String(16))
    fail_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    prev_machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prev_source_file: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    prev_tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    operator: Mapped[str] = mapped_column(String(64), index=True)
    operator_role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class AoiQcOverride(Base):
    """品质人工将 AOI FAIL 改判为 PASS 的审计记录（不删原机台 FAIL 痕迹字段在本表）。"""

    __tablename__ = "aoi_qc_overrides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    prev_result: Mapped[str] = mapped_column(String(16))
    new_result: Mapped[str] = mapped_column(String(16), default="PASS")
    prev_machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prev_source_file: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    prev_tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(String(256))
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    operator: Mapped[str] = mapped_column(String(64), index=True)
    operator_role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    storage: Mapped[str] = mapped_column(String(16), default="hot")  # hot | archive
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ProcessDefectImportBatch(Base):
    """制程不良 Excel 导入批次"""

    __tablename__ = "process_defect_import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(256))
    operator: Mapped[str] = mapped_column(String(64), index=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    customers: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    year_months: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    replaced_rows: Mapped[int] = mapped_column(Integer, default=0)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ProcessDefectRecord(Base):
    """制程不良明细（来自品质 Excel 导入）"""

    __tablename__ = "process_defect_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, index=True)
    seq_no: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    report_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    defect_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)  # YYYY-MM
    customer_project: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    ref_des: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    defect_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    phenomenon: Mapped[str] = mapped_column(String(128), default="", index=True)
    phenomenon_norm: Mapped[str] = mapped_column(String(128), default="", index=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    station: Mapped[str] = mapped_column(String(32), default="", index=True)
    inspect_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    defect_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    good_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    defect_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    close_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ComplaintImportBatch(Base):
    """客诉 Excel 导入批次"""

    __tablename__ = "complaint_import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(256))
    operator: Mapped[str] = mapped_column(String(64), index=True)
    customer: Mapped[str] = mapped_column(String(64), default="", index=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    image_count: Mapped[int] = mapped_column(Integer, default=0)
    year_months: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    replaced_rows: Mapped[int] = mapped_column(Integer, default=0)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ComplaintRecord(Base):
    """客诉/检修不良明细"""

    __tablename__ = "complaint_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(Integer, index=True)
    customer: Mapped[str] = mapped_column(String(64), default="", index=True)
    sheet_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    complaint_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    barcode: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    pcba_code: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    station: Mapped[str] = mapped_column(String(64), default="", index=True)
    ref_des: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    phenomenon: Mapped[str] = mapped_column(String(128), default="")
    phenomenon_norm: Mapped[str] = mapped_column(String(128), default="", index=True)
    category: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    qty: Mapped[float] = mapped_column(Float, default=1)
    dept: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    analysis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    action: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ComplaintImage(Base):
    """客诉不良图片"""

    __tablename__ = "complaint_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    record_id: Mapped[int] = mapped_column(Integer, index=True)
    batch_id: Mapped[int] = mapped_column(Integer, index=True)
    rel_path: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(64), default="image/jpeg")
    sort_no: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class IctBoardResult(Base):
    """ICT 单板测试结果（按条码唯一，可归属采购单）"""

    __tablename__ = "ict_board_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    model_mid: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    model_ver: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    laser_date: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, index=True)
    seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    board_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="UNKNOWN", index=True)
    machine_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    ict_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    source_host: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class IctSyncFile(Base):
    """已处理的 ICT 源文件（按机台+文件名）"""

    __tablename__ = "ict_sync_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    filename: Mapped[str] = mapped_column(String(256), index=True)
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AteBoardResult(Base):
    """ATE/组装机台结果：同板码可按阶段各一行（老化前=组装ATE测试，老化后=组装老化）。"""

    __tablename__ = "ate_board_results"
    __table_args__ = (
        UniqueConstraint(
            "barcode",
            "program_name",
            name="uq_ate_board_results_barcode_phase",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    result: Mapped[str] = mapped_column(String(16), default="UNKNOWN", index=True)
    work_order_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    fixture_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    part_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    # 老化前/老化后写入固定阶段名；其它机台程序名原样存。空串表示无阶段（板级 ATE）
    program_name: Mapped[str] = mapped_column(String(128), default="")
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    duration: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    machine_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    source_host: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    detail_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    mo_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AteSyncFile(Base):
    """已处理的 ATE Excel 源文件（按机台+文件名）"""

    __tablename__ = "ate_sync_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    filename: Mapped[str] = mapped_column(String(256), index=True)
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProcessScanRecord(Base):
    """产线工序扫码（插件 / 后焊 / 三防），按条码+工位唯一"""

    __tablename__ = "process_scan_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    station: Mapped[str] = mapped_column(String(32), index=True)  # plugin / post_solder / coating
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # 销售行键：同单同料多行按数量归类（与订单进度一致）
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=now_shanghai, index=True)
    # DIP 炉后 AOI 推送：机台原始 / 人工复判 / 最终判定（普通扫码可空）
    ori_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    manual_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    final_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

class PostOvenAoiBoardResult(Base):
    """DIP 炉后 AOI 单板明细（与后焊过站并行；订单抽屉按 SMT-AOI 样式展示）。"""

    __tablename__ = "post_oven_aoi_board_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    model_mid: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)
    model_ver: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    laser_date: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, index=True)
    seq: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    model_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    side: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    result: Mapped[str] = mapped_column(String(16), default="UNKNOWN", index=True)
    ori_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    manual_result: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    site_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    line_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prod_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    program_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    point_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    bad_point_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    aoi_remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    defect_summary: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    defect_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SmtBindRecord(Base):
    """SMT/DIP 绑料：板码 + 站码 + 物料批次。"""

    __tablename__ = "smt_bind_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    station: Mapped[str] = mapped_column(String(32), index=True)
    material_lot: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    mo_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="")
    operator: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=now_shanghai, index=True)


class BoardRepairTicket(Base):
    """板级维修单：不良 → 维修站 → 关闭后可重过失败站。"""

    __tablename__ = "board_repair_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True)
    fail_station: Mapped[str] = mapped_column(String(32), default="", index=True)
    # smt / dip / assy：按不良来源工序归段，三个维修台各自只看本段
    repair_segment: Mapped[str] = mapped_column(String(16), default="", index=True)
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    line_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="")
    # open / repairing / closed
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    # 维修留档：不良现象 / 位号 / 怎么修好
    defect_symptom: Mapped[str] = mapped_column(String(512), default="")
    repair_refdes: Mapped[str] = mapped_column(String(256), default="")
    repair_action: Mapped[str] = mapped_column(String(512), default="")
    opened_by: Mapped[str] = mapped_column(String(64), default="")
    started_by: Mapped[str] = mapped_column(String(64), default="")
    closed_by: Mapped[str] = mapped_column(String(64), default="")
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=now_shanghai, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class BoardRepairPart(Base):
    """维修换料明细（可选）；据此开补料调拨。"""

    __tablename__ = "board_repair_parts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(Integer, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    spec: Mapped[str] = mapped_column(String(512), default="")
    refdes: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[float] = mapped_column(Float, default=1)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OpsAuditLog(Base):
    """运营写操作审计（不含产线扫码热路径）。"""

    __tablename__ = "ops_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    actor: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    target_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    detail_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class StationManualConfirm(Base):
    """订单行级工序人工确认（成型等不做扫码的站）。"""

    __tablename__ = "station_manual_confirms"
    __table_args__ = (
        UniqueConstraint("line_key", "station", name="uq_station_manual_confirm_line_station"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    station: Mapped[str] = mapped_column(String(32), index=True)  # prep / ...
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | done
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class DipFirstArticleSession(Base):
    """DIP 首件对料会话（品质留档；不参与产线扫码卡控）。"""

    __tablename__ = "dip_first_article_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="in_progress", index=True)
    # in_progress / passed / cancelled
    operator: Mapped[str] = mapped_column(String(64), default="", index=True)
    board_image_rel: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    board_image_content_type: Mapped[str] = mapped_column(String(64), default="image/jpeg")
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class DipFirstArticleLine(Base):
    """DIP 首件对料明细（快照自订单 DIP BOM）。"""

    __tablename__ = "dip_first_article_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, index=True)
    bom_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    position: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    qty_per: Mapped[float] = mapped_column(Float, default=1)
    process: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    mount_type: Mapped[str] = mapped_column(String(16), default="DIP")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # pending / pass / fail
    ocr_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recognized_code: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    verify_method: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # ocr / manual
    material_image_rel: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    verified_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sort_no: Mapped[int] = mapped_column(Integer, default=0)


class SmtIpqcSession(Base):
    """SMT 巡检查料会话（品质留档；不参与产线扫码卡控；无需总图）。"""

    __tablename__ = "smt_ipqc_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    line_key: Mapped[str] = mapped_column(String(128), index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="in_progress", index=True)
    # in_progress / passed / cancelled
    operator: Mapped[str] = mapped_column(String(64), default="", index=True)
    remark: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 巡检面：A / B（站位表 T→A、B→B）；空=无站位时的整单 BOM 抽检
    inspect_side: Mapped[str] = mapped_column(String(8), default="", index=True)


class SmtIpqcLine(Base):
    """SMT 巡检查料明细（快照自订单 SMT BOM，可附站位表信息）。"""

    __tablename__ = "smt_ipqc_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, index=True)
    bom_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    seq: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    spec: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    position: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    qty_per: Mapped[float] = mapped_column(Float, default=1)
    process: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    mount_type: Mapped[str] = mapped_column(String(16), default="SMT")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # pending / pass / fail
    ocr_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recognized_code: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    verify_method: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    material_image_rel: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    verified_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sort_no: Mapped[int] = mapped_column(Integer, default=0)
    # 站位表快照（可空：无站位表时仅 BOM）
    station_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    feeder: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    station_material_spec: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    station_side: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    in_station_table: Mapped[bool] = mapped_column(Boolean, default=False)
    # 站位表文件名 _1/_2 → 1 号机 / 2 号机（巡检先核完 1 再核 2）
    station_machine_no: Mapped[int] = mapped_column(Integer, default=0)


class SmtStationFile(Base):
    """SMT 站位表文件（共享盘只读同步；不参与扫码卡控）。"""

    __tablename__ = "smt_station_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rel_path: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    folder_name: Mapped[str] = mapped_column(String(256), default="", index=True)
    filename: Mapped[str] = mapped_column(String(256), default="")
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    side: Mapped[str] = mapped_column(String(16), default="", index=True)
    program_name: Mapped[str] = mapped_column(String(256), default="")
    machine_area: Mapped[str] = mapped_column(String(64), default="")
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    source_path: Mapped[str] = mapped_column(String(512), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)


class SmtStationRow(Base):
    """SMT 站位表明细行。"""

    __tablename__ = "smt_station_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_id: Mapped[int] = mapped_column(Integer, index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    side: Mapped[str] = mapped_column(String(16), default="")
    machine_id: Mapped[str] = mapped_column(String(64), default="")
    station_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    feeder: Mapped[str] = mapped_column(String(64), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    material_spec: Mapped[str] = mapped_column(String(256), default="", index=True)
    positions: Mapped[str] = mapped_column(String(1024), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")
    sort_no: Mapped[int] = mapped_column(Integer, default=0)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


# —— 景立 ERP 阶段 0：主数据 / 仓库维度 / 单据编号 ——


class ErpCustomer(Base):
    """主数据·客户资料（销售域，非 SRM 配置）"""

    __tablename__ = "erp_customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="", index=True)
    short_name: Mapped[str] = mapped_column(String(64), default="")
    contact: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(64), default="")
    address: Mapped[str] = mapped_column(String(512), default="")
    tax_no: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    # 三证图片：相对 /static 的路径，如 uploads/customers/1/business.jpg
    cert_business: Mapped[str] = mapped_column(String(512), default="")
    cert_org: Mapped[str] = mapped_column(String(512), default="")
    cert_tax: Mapped[str] = mapped_column(String(512), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpSupplier(Base):
    """主数据·供应商"""

    __tablename__ = "erp_suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="", index=True)
    short_name: Mapped[str] = mapped_column(String(64), default="")
    contact: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(64), default="")
    address: Mapped[str] = mapped_column(String(512), default="")
    tax_no: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpWarehouse(Base):
    """仓库维度：良品仓 / 待检仓 / 退货仓等"""

    __tablename__ = "erp_warehouses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    # good | inspect | return | wip | other
    wh_type: Mapped[str] = mapped_column(String(16), default="good", index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_no: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpStockProduct(Base):
    """库存产品 / 可售成品档案（备货与价格引用）"""

    __tablename__ = "erp_stock_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_code: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    spec: Mapped[str] = mapped_column(String(512), default="")
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    category: Mapped[str] = mapped_column(String(64), default="")
    can_stock: Mapped[bool] = mapped_column(Boolean, default=True)
    safety_qty: Mapped[float] = mapped_column(Float, default=0)
    # MC：供料方式 purchase|customer|none
    supply_mode: Mapped[str] = mapped_column(String(24), default="purchase", index=True)
    # PC：制造方式 make|outsource（对成品/可制造件；元件默认 make 无意义，委外看 outsource）
    make_mode: Mapped[str] = mapped_column(String(24), default="make", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpPriceItem(Base):
    """价格管理：标准价 / 客户协议价"""

    __tablename__ = "erp_price_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # standard | customer
    price_type: Mapped[str] = mapped_column(String(16), default="standard", index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    effective_from: Mapped[str] = mapped_column(String(16), default="")
    effective_to: Mapped[str] = mapped_column(String(16), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DocNumberSeq(Base):
    """单据编号序列：前缀 + 日期 + 流水"""

    __tablename__ = "doc_number_seqs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_type: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(16), default="")
    name: Mapped[str] = mapped_column(String(64), default="")
    date_fmt: Mapped[str] = mapped_column(String(16), default="%Y%m%d")
    seq_width: Mapped[int] = mapped_column(Integer, default=4)
    last_date: Mapped[str] = mapped_column(String(16), default="")
    last_seq: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 景立 ERP 阶段 1：售前闭环 ——


class PresalesInquiry(Base):
    """询价单"""

    __tablename__ = "presales_inquiries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inquiry_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    contact: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(256), default="")
    # draft / submitted / quoting / quoted / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PresalesInquiryLine(Base):
    """询价单行"""

    __tablename__ = "presales_inquiry_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inquiry_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    spec: Mapped[str] = mapped_column(String(512), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    remark: Mapped[str] = mapped_column(String(256), default="")


class SampleDesign(Base):
    """设计 / 打样任务（报价确认后）"""

    __tablename__ = "sample_designs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    design_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    inquiry_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    quote_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    product_code: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    # draft / designing / sampling / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    owner: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SampleOrder(Base):
    """打样订单"""

    __tablename__ = "sample_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sample_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    inquiry_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    quote_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    design_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    product_code: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(16), default="")
    # 打样属性：new_product / revise / competitive 等自由文本
    sample_attr: Mapped[str] = mapped_column(String(64), default="new_product")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # draft / confirmed / in_progress / done / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpSalesOrder(Base):
    """销售订单头（报价转入 / 手工 / 打样转量产 / 库管王同步）"""

    __tablename__ = "erp_sales_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    so_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # sales / sample_convert / srm_import / kgw_import
    order_kind: Mapped[str] = mapped_column(String(16), default="sales", index=True)
    # board=单板 / finished=组装成品 / repair=返修 / self_purchase=自购料
    order_category: Mapped[str] = mapped_column(String(16), default="board", index=True)
    inquiry_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    quote_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    sample_order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    customer_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    external_po_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    source_srm_line_key: Mapped[str] = mapped_column(String(128), default="", index=True)
    # 库管王对齐字段（列表展示）
    doc_date: Mapped[str] = mapped_column(String(32), default="", index=True)
    delivery_date: Mapped[str] = mapped_column(String(32), default="", index=True)
    salesperson: Mapped[str] = mapped_column(String(64), default="")
    tax_method: Mapped[str] = mapped_column(String(32), default="")
    tax_rate: Mapped[float] = mapped_column(Float, default=0)
    status_name: Mapped[str] = mapped_column(String(64), default="")
    total_amount: Mapped[float] = mapped_column(Float, default=0)
    kgw_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # 下推计划前是否强制行绑定工程 BOM（可配置）
    require_bom: Mapped[bool] = mapped_column(Boolean, default=True)
    # 工程确认工序（订单流程：销售确认后、MRP 前）
    eng_process_json: Mapped[str] = mapped_column(String(2048), default="")
    eng_process_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    eng_process_confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    eng_process_confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 工程核对 BOM：须查看明细并确认坐标/Gerber，不能因已绑 BOM 编号自动完成
    eng_bom_checked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    eng_bom_checked_by: Mapped[str] = mapped_column(String(64), default="")
    eng_bom_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    eng_bom_check_json: Mapped[str] = mapped_column(String(1024), default="")
    # 销售确认订单痕迹（流程窗口展示）
    so_confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    so_confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 商务提交财务审核痕迹（录单节点展示）
    finance_submitted_by: Mapped[str] = mapped_column(String(64), default="")
    finance_submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 财务审核订单
    finance_approved_by: Mapped[str] = mapped_column(String(64), default="")
    finance_approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 财务确认当时快照（订单头+明细金额等，留存备查）
    finance_confirm_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    # 工程核对当时快照（BOM 绑定+工序+勾选，留存备查）
    eng_confirm_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    # 录单来源确认：客供 / 采购 / 部分采购
    material_source: Mapped[str] = mapped_column(String(16), default="")
    stencil_source: Mapped[str] = mapped_column(String(16), default="")
    wave_fixture_source: Mapped[str] = mapped_column(String(16), default="")
    test_fixture_source: Mapped[str] = mapped_column(String(16), default="")
    # draft / confirmed / planning / executing / partial_shipped / done / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpSalesOrderLine(Base):
    """销售订单行"""

    __tablename__ = "erp_sales_order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    so_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    spec: Mapped[str] = mapped_column(String(512), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    engineering_fee: Mapped[float] = mapped_column(Float, default=0)
    amount: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(16), default="")
    shipped_qty: Mapped[float] = mapped_column(Float, default=0)
    shipped_total: Mapped[float] = mapped_column(Float, default=0)
    return_qty: Mapped[float] = mapped_column(Float, default=0)
    goods_category: Mapped[str] = mapped_column(String(64), default="")
    tax_rate: Mapped[float] = mapped_column(Float, default=0)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    bom_no: Mapped[str] = mapped_column(String(64), default="")
    # 商务按型号勾选的大工序码 JSON 数组，如 ["SMT","DIP","ICT","ASSY","PACK"]
    major_process_json: Mapped[str] = mapped_column(Text, default="")
    # 客户工单号（A103 等同料号多行时用来区分，如 WWGD80-260912003）
    customer_wo_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class ErpStockOrder(Base):
    """备货单（无客户或内部备货；确认后可进 MRP）"""

    __tablename__ = "erp_stock_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # internal / customer（有客户时可选）
    stock_kind: Mapped[str] = mapped_column(String(16), default="internal", index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    warehouse_code: Mapped[str] = mapped_column(String(32), default="GOOD")
    # draft / confirmed / planning / done / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErpStockOrderLine(Base):
    """备货单行"""

    __tablename__ = "erp_stock_order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stock_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class SampleMail(Base):
    """样品邮寄 / 样品链接登记"""

    __tablename__ = "sample_mails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mail_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    inquiry_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    # mail / link
    channel: Mapped[str] = mapped_column(String(16), default="mail")
    tracking_no: Mapped[str] = mapped_column(String(128), default="")
    link_url: Mapped[str] = mapped_column(String(512), default="")
    # draft / sent / received / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    sent_at: Mapped[str] = mapped_column(String(32), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SampleLoan(Base):
    """借样单（阶段8可还入/转销售）"""

    __tablename__ = "sample_loans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    loan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    product_code: Mapped[str] = mapped_column(String(128), default="")
    product_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=1)
    # draft / lent / returned / converted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    lent_at: Mapped[str] = mapped_column(String(32), default="")
    expect_return_at: Mapped[str] = mapped_column(String(32), default="")
    returned_at: Mapped[str] = mapped_column(String(32), default="")
    converted_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 阶段3：计划中枢 ——


class CustomerForecast(Base):
    """客户预告头（需求输入）"""

    __tablename__ = "customer_forecasts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    # draft / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CustomerForecastLine(Base):
    __tablename__ = "customer_forecast_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class PurchaseForecast(Base):
    """采购预告头（采购侧提前量，可选参与 MRP）"""

    __tablename__ = "purchase_forecasts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    # draft / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseForecastLine(Base):
    __tablename__ = "purchase_forecast_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")


class MrpRun(Base):
    """一次 MRP 运算记录"""

    __tablename__ = "mrp_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # draft / generated / void
    status: Mapped[str] = mapped_column(String(24), default="generated", index=True)
    source_so_ids: Mapped[str] = mapped_column(Text, default="")  # 逗号分隔
    source_stock_ids: Mapped[str] = mapped_column(Text, default="")
    demand_count: Mapped[int] = mapped_column(Integer, default=0)
    purchase_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    production_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    outsource_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchasePlan(Base):
    __tablename__ = "purchase_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mrp_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # draft / confirmed / released / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchasePlanLine(Base):
    __tablename__ = "purchase_plan_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    source_type: Mapped[str] = mapped_column(String(24), default="")  # sales / stock / forecast
    source_no: Mapped[str] = mapped_column(String(64), default="")
    source_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # purchase=厂内采购（须 promise_date）；customer_supply=客供
    supply_source: Mapped[str] = mapped_column(String(24), default="purchase", index=True)
    promise_date: Mapped[str] = mapped_column(String(16), default="")  # 采购预计到货交期
    remark: Mapped[str] = mapped_column(String(256), default="")


class ShipPlan(Base):
    """PMC 发货计划：确认后下推出货仓（半成品/成品仓待出）。"""

    __tablename__ = "ship_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # draft / confirmed / done / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    plan_date: Mapped[str] = mapped_column(String(16), default="", index=True)
    customer_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    # board | finished | mixed
    category: Mapped[str] = mapped_column(String(24), default="", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ShipPlanLine(Base):
    __tablename__ = "ship_plan_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    line_key: Mapped[str] = mapped_column(String(128), default="", index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_id: Mapped[str] = mapped_column(String(64), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    model_code: Mapped[str] = mapped_column(String(128), default="")
    model_name: Mapped[str] = mapped_column(String(256), default="")
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    category: Mapped[str] = mapped_column(String(24), default="")
    plan_qty: Mapped[float] = mapped_column(Float, default=0)
    shipped_qty: Mapped[float] = mapped_column(Float, default=0)
    pending_snapshot: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class ProductionPlan(Base):
    __tablename__ = "production_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mrp_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductionPlanLine(Base):
    __tablename__ = "production_plan_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_type: Mapped[str] = mapped_column(String(24), default="")
    source_no: Mapped[str] = mapped_column(String(64), default="")
    source_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # 同单同料多行：按销售订单行拆计划，禁止串挂
    source_so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class OutsourcePlan(Base):
    __tablename__ = "outsource_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mrp_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourcePlanLine(Base):
    __tablename__ = "outsource_plan_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    process: Mapped[str] = mapped_column(String(128), default="")
    source_type: Mapped[str] = mapped_column(String(24), default="")
    source_no: Mapped[str] = mapped_column(String(64), default="")
    source_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


# —— 阶段4：采购执行链 ——


class PurchaseOrder(Base):
    """采购单"""

    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    supplier_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    source_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_plan_no: Mapped[str] = mapped_column(String(32), default="")
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    # draft / confirmed / partial / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(16), default="")
    arrived_qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    received_qty: Mapped[float] = mapped_column(Float, default=0)
    returned_qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class PurchaseArrivalBarcode(Base):
    __tablename__ = "purchase_arrival_barcodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(Integer, index=True)
    po_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    barcode: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[float] = mapped_column(Float, default=1)
    scanned_by: Mapped[str] = mapped_column(String(64), default="")
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    remark: Mapped[str] = mapped_column(String(256), default="")


class PurchaseInspect(Base):
    __tablename__ = "purchase_inspects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspect_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    po_id: Mapped[int] = mapped_column(Integer, index=True)
    po_no: Mapped[str] = mapped_column(String(32), default="")
    warehouse_code: Mapped[str] = mapped_column(String(32), default="INSPECT")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    result: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    judged_by: Mapped[str] = mapped_column(String(64), default="")
    judged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseInspectLine(Base):
    __tablename__ = "purchase_inspect_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspect_id: Mapped[int] = mapped_column(Integer, index=True)
    po_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    remark: Mapped[str] = mapped_column(String(256), default="")


class PurchaseReceipt(Base):
    __tablename__ = "purchase_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    po_id: Mapped[int] = mapped_column(Integer, index=True)
    po_no: Mapped[str] = mapped_column(String(32), default="")
    inspect_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="GOOD")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseReceiptLine(Base):
    __tablename__ = "purchase_receipt_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_id: Mapped[int] = mapped_column(Integer, index=True)
    po_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class PurchaseReturn(Base):
    __tablename__ = "purchase_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    po_id: Mapped[int] = mapped_column(Integer, index=True)
    po_no: Mapped[str] = mapped_column(String(32), default="")
    inspect_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="RETURN")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseReturnLine(Base):
    __tablename__ = "purchase_return_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_id: Mapped[int] = mapped_column(Integer, index=True)
    po_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    remark: Mapped[str] = mapped_column(String(256), default="")


class ApPayableStub(Base):
    """应付台账（采购/委外入库等过账挂钩；阶段9核销）"""

    __tablename__ = "ap_payable_stubs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String(32), default="purchase_receipt", index=True)
    source_id: Mapped[int] = mapped_column(Integer, index=True)
    source_no: Mapped[str] = mapped_column(String(32), default="")
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    settled_amount: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 阶段5：生产执行链 ——


class ProductionOrder(Base):
    """生产单"""

    __tablename__ = "production_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mo_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    source_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_plan_no: Mapped[str] = mapped_column(String(32), default="")
    source_plan_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_so_no: Mapped[str] = mapped_column(String(32), default="")
    # 同单同料多行：按销售订单行拆加工单，禁止共用
    source_so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    work_line: Mapped[str] = mapped_column(String(128), default="")  # 兼容：同 SMT 线
    work_line_smt: Mapped[str] = mapped_column(String(128), default="")
    work_line_dip: Mapped[str] = mapped_column(String(128), default="")
    work_team: Mapped[str] = mapped_column(String(64), default="")
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    issued_sets: Mapped[float] = mapped_column(Float, default=0)
    qa_pass_qty: Mapped[float] = mapped_column(Float, default=0)
    qa_fail_qty: Mapped[float] = mapped_column(Float, default=0)
    fg_qty: Mapped[float] = mapped_column(Float, default=0)
    # draft / released / issuing / in_process / qa / fg_done / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    # 编码规则分配（导出给工程打印）：PCBA + YYMMDD + 流水4位 + 可选后缀
    code_pcba: Mapped[str] = mapped_column(String(128), default="")
    code_day: Mapped[str] = mapped_column(String(8), default="")
    code_seq_from: Mapped[int] = mapped_column(Integer, default=0)
    code_seq_to: Mapped[int] = mapped_column(Integer, default=0)
    code_suffix: Mapped[str] = mapped_column(String(16), default="")
    # MRS 式工艺路线快照 JSON：{version,source,steps:[{seq,route_no,route_name,type,enabled}]}
    route_steps: Mapped[str] = mapped_column(Text, default="")
    # 工单条码（WO:{mo_no}），扫码领料/过站绑定
    wo_barcode: Mapped[str] = mapped_column(String(64), default="", index=True)
    # 进度卡点落库：列表只读，扫码/AOI/成型/领料/入库时回写
    stuck_label: Mapped[str] = mapped_column(String(64), default="")
    stuck_path: Mapped[str] = mapped_column(String(512), default="")
    stuck_station: Mapped[str] = mapped_column(String(32), default="")
    stuck_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProcessStationRecord(Base):
    """工序记录：成型 / SMT / DIP / ICT / 烧录 / FCT / 三防 / 组装 / 整机测试 / 包装。"""

    __tablename__ = "process_station_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mo_id: Mapped[int] = mapped_column(Integer, index=True)
    mo_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    so_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    station: Mapped[str] = mapped_column(String(16), default="", index=True)
    station_name: Mapped[str] = mapped_column(String(32), default="")
    # pass / fail
    result: Mapped[str] = mapped_column(String(16), default="fail", index=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    lot_no: Mapped[str] = mapped_column(String(64), default="")
    fixture_no: Mapped[str] = mapped_column(String(64), default="")
    operator: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ProductionBarcode(Base):
    __tablename__ = "production_barcodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mo_id: Mapped[int] = mapped_column(Integer, index=True)
    barcode: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    source_so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    scanned_by: Mapped[str] = mapped_column(String(64), default="")
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    remark: Mapped[str] = mapped_column(String(256), default="")


class ProdMaterialDoc(Base):
    """生产调拨发料/补料/退仓单头（仓库 → 工序线边仓）"""

    __tablename__ = "prod_material_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # issue=调拨发料 / supplement=补料调拨 / return=线边退仓
    kind: Mapped[str] = mapped_column(String(16), default="issue", index=True)
    mo_id: Mapped[int] = mapped_column(Integer, index=True)
    mo_no: Mapped[str] = mapped_column(String(32), default="")
    # draft / audited / received(已发出) / confirmed(已调入线边) / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    audited_by: Mapped[str] = mapped_column(String(64), default="")
    audited_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    received_by: Mapped[str] = mapped_column(String(64), default="")
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 目标线边仓 LS-SMT / LS-DIP / LS-ASSY；空=旧单未写死
    line_wh_code: Mapped[str] = mapped_column(String(16), default="")
    # 来源：空=普通制令；shop_supp=车间申补（超损/坏料）；兼容旧 repair
    source: Mapped[str] = mapped_column(String(24), default="", index=True)
    # 关联维修单（维修坏料补料时）
    ticket_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    # loss=生产超损补料 / repair_fail=维修坏料补料
    supplement_category: Mapped[str] = mapped_column(String(24), default="", index=True)
    # 工段：smt_repair / dip_solder / board_func / board_qa / assy_loss / assy_repair / mo_supp*
    shop_segment: Mapped[str] = mapped_column(String(32), default="", index=True)
    # 车间申补两级审：draft → l1_ok → audited(二级过=推仓)
    l1_by: Mapped[str] = mapped_column(String(64), default="")
    l1_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    l2_by: Mapped[str] = mapped_column(String(64), default="")
    l2_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 部门（SMT/DIP/组装）点收：核对线边实发数量后确认已收到
    dept_received_by: Mapped[str] = mapped_column(String(64), default="")
    dept_received_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AppSetting(Base):
    """系统键值配置（如车间申补二级审核人名单）。"""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SysTodo(Base):
    """系统内审核/待办推送（按接收账号；顶栏角标）。"""

    __tablename__ = "sys_todos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    biz_type: Mapped[str] = mapped_column(String(48), default="", index=True)
    biz_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    to_user: Mapped[str] = mapped_column(String(64), default="", index=True)
    from_user: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(128), default="")
    summary: Mapped[str] = mapped_column(String(512), default="")
    path: Mapped[str] = mapped_column(String(256), default="")
    # unread / done
    status: Mapped[str] = mapped_column(String(16), default="unread", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ProdMaterialLine(Base):
    __tablename__ = "prod_material_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[int] = mapped_column(Integer, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    received_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    remark: Mapped[str] = mapped_column(String(256), default="")


class ProductionQa(Base):
    __tablename__ = "production_qas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    qa_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mo_id: Mapped[int] = mapped_column(Integer, index=True)
    mo_no: Mapped[str] = mapped_column(String(32), default="")
    # draft / judged / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    # pending / pass / fail / partial
    result: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    judged_by: Mapped[str] = mapped_column(String(64), default="")
    judged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FgReceipt(Base):
    __tablename__ = "fg_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mo_id: Mapped[int] = mapped_column(Integer, index=True)
    mo_no: Mapped[str] = mapped_column(String(32), default="")
    qa_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="GOOD")
    # 入库直接出库开关（阶段7生成出库草稿）
    direct_outbound: Mapped[bool] = mapped_column(Boolean, default=False)
    # draft / posted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 阶段6：委外执行链 ——


class OutsourceOrder(Base):
    """委外单"""

    __tablename__ = "outsource_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ww_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    supplier_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    process: Mapped[str] = mapped_column(String(128), default="")
    source_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_plan_no: Mapped[str] = mapped_column(String(32), default="")
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    # draft / confirmed / shipped / partial / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceOrderLine(Base):
    __tablename__ = "outsource_order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    process: Mapped[str] = mapped_column(String(128), default="")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    shipped_qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    received_qty: Mapped[float] = mapped_column(Float, default=0)
    returned_qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class OutsourceShipDoc(Base):
    """发料给委外（扣内部库存，记在途语义）"""

    __tablename__ = "outsource_ship_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ship_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_no: Mapped[str] = mapped_column(String(32), default="")
    # draft / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceShipLine(Base):
    __tablename__ = "outsource_ship_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ship_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")


class OutsourceBarcode(Base):
    __tablename__ = "outsource_barcodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    barcode: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[float] = mapped_column(Float, default=1)
    scanned_by: Mapped[str] = mapped_column(String(64), default="")
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceInspect(Base):
    __tablename__ = "outsource_inspects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspect_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_no: Mapped[str] = mapped_column(String(32), default="")
    warehouse_code: Mapped[str] = mapped_column(String(32), default="INSPECT")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    result: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    judged_by: Mapped[str] = mapped_column(String(64), default="")
    judged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceInspectLine(Base):
    __tablename__ = "outsource_inspect_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspect_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")


class OutsourceReceipt(Base):
    """委托入库单（合格）"""

    __tablename__ = "outsource_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_no: Mapped[str] = mapped_column(String(32), default="")
    inspect_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="GOOD")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceReceiptLine(Base):
    __tablename__ = "outsource_receipt_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)


class OutsourceReturn(Base):
    __tablename__ = "outsource_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    ww_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_no: Mapped[str] = mapped_column(String(32), default="")
    inspect_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="RETURN")
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OutsourceReturnLine(Base):
    __tablename__ = "outsource_return_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_id: Mapped[int] = mapped_column(Integer, index=True)
    ww_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")


# —— 阶段7：销售出货 ——


class SalesIssue(Base):
    """销售出库单（按销售订单行扣成品）"""

    __tablename__ = "sales_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    customer_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="GOOD")
    # draft / posted / delivered / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    source_fg_receipt_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesIssueLine(Base):
    __tablename__ = "sales_issue_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(Integer, index=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    packed_qty: Mapped[float] = mapped_column(Float, default=0)


class SalesIssueBarcode(Base):
    """出库打包条码（MVP：挂出库单，可走现有箱标签页）"""

    __tablename__ = "sales_issue_barcodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(Integer, index=True)
    barcode: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[float] = mapped_column(Float, default=1)
    box_no: Mapped[str] = mapped_column(String(64), default="")
    scanned_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DeliveryNote(Base):
    """发货单（业务单据）"""

    __tablename__ = "delivery_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # 可来自销售出库；也可由发货计划直接生成草稿（此时可空）
    issue_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    issue_no: Mapped[str] = mapped_column(String(32), default="")
    ship_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    ship_plan_no: Mapped[str] = mapped_column(String(32), default="")
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    customer_code: Mapped[str] = mapped_column(String(64), default="")
    # draft / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    ship_date: Mapped[str] = mapped_column(String(16), default="")
    carrier: Mapped[str] = mapped_column(String(64), default="")
    tracking_no: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DeliveryNoteLine(Base):
    __tablename__ = "delivery_note_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_id: Mapped[int] = mapped_column(Integer, index=True)
    issue_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)


class ArReceivableStub(Base):
    """应收台账（发货确认等挂钩；阶段9核销）"""

    __tablename__ = "ar_receivable_stubs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String(32), default="delivery_note", index=True)
    source_id: Mapped[int] = mapped_column(Integer, index=True)
    source_no: Mapped[str] = mapped_column(String(32), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    settled_amount: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 阶段8：售后与仓储辅助 ——


class ComplaintDoc(Base):
    """业务投诉单（与品质 Excel 客诉看板分离）"""

    __tablename__ = "complaint_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    complaint_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="")
    delivery_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    delivery_no: Mapped[str] = mapped_column(String(32), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(256), default="")
    content: Mapped[str] = mapped_column(String(1024), default="")
    # draft / open / closed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesReturn(Base):
    """销售出库退货单"""

    __tablename__ = "sales_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="")
    issue_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    issue_no: Mapped[str] = mapped_column(String(32), default="")
    delivery_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    delivery_no: Mapped[str] = mapped_column(String(32), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    warehouse_code: Mapped[str] = mapped_column(String(32), default="RETURN")
    # draft / confirmed / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    # none / reissue / replenish / rework / iqc
    branch: Mapped[str] = mapped_column(String(24), default="none", index=True)
    # "" / internal（内部不良）/ incoming（来料不良）
    defect_kind: Mapped[str] = mapped_column(String(24), default="")
    reissue_issue_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reissue_delivery_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    replenish_mo_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    flow_doc_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    flow_doc_no: Mapped[str] = mapped_column(String(32), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesReturnLine(Base):
    __tablename__ = "sales_return_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_id: Mapped[int] = mapped_column(Integer, index=True)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    unit_price: Mapped[float] = mapped_column(Float, default=0)


class StocktakeDoc(Base):
    """库存盘点单"""

    __tablename__ = "stocktake_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stocktake_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    stock_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    # draft / posted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StocktakeLine(Base):
    __tablename__ = "stocktake_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stocktake_id: Mapped[int] = mapped_column(Integer, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    book_qty: Mapped[float] = mapped_column(Float, default=0)
    count_qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")


class TransferDoc(Base):
    """库存调拨 / 库存出库（kind=transfer|out）"""

    __tablename__ = "transfer_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # transfer / out
    kind: Mapped[str] = mapped_column(String(16), default="transfer", index=True)
    from_owner: Mapped[str] = mapped_column(String(64), default="internal", index=True)
    to_owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    # draft / posted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TransferLine(Base):
    __tablename__ = "transfer_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transfer_id: Mapped[int] = mapped_column(Integer, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")


# —— 阶段9：财务应收应付与出纳 ——


class CashAccount(Base):
    """出纳账户"""

    __tablename__ = "cash_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    # cash / bank
    kind: Mapped[str] = mapped_column(String(16), default="bank", index=True)
    opening_balance: Mapped[float] = mapped_column(Float, default=0)
    balance: Mapped[float] = mapped_column(Float, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CashLedger(Base):
    """出纳流水"""

    __tablename__ = "cash_ledgers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    account_code: Mapped[str] = mapped_column(String(32), default="")
    # payment / receipt / manual / reimbursement / transfer_out / transfer_in
    movement_type: Mapped[str] = mapped_column(String(24), index=True)
    amount: Mapped[float] = mapped_column(Float, default=0)  # 正=收入，负=支出
    balance_after: Mapped[float] = mapped_column(Float, default=0)
    ref_type: Mapped[str] = mapped_column(String(32), default="")
    ref_no: Mapped[str] = mapped_column(String(32), default="")
    counterparty: Mapped[str] = mapped_column(String(128), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    operator: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class PaymentRequest(Base):
    """付款申请单（需审批）"""

    __tablename__ = "payment_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    # draft / submitted / approved / rejected / paid / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    approved_by: Mapped[str] = mapped_column(String(64), default="")
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    payment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PaymentRequestLine(Base):
    __tablename__ = "payment_request_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(Integer, index=True)
    ap_id: Mapped[int] = mapped_column(Integer, index=True)
    ap_source_no: Mapped[str] = mapped_column(String(32), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)


class PaymentDoc(Base):
    """付款单"""

    __tablename__ = "payment_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    request_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    request_no: Mapped[str] = mapped_column(String(32), default="")
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    supplier_name: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    # draft / posted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReceiptDoc(Base):
    """收款单"""

    __tablename__ = "receipt_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    # draft / posted / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReceiptDocLine(Base):
    __tablename__ = "receipt_doc_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_id: Mapped[int] = mapped_column(Integer, index=True)
    ar_id: Mapped[int] = mapped_column(Integer, index=True)
    ar_source_no: Mapped[str] = mapped_column(String(32), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)


class InvoiceReg(Base):
    """发票登记（简版）"""

    __tablename__ = "invoice_regs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    # in / out
    direction: Mapped[str] = mapped_column(String(8), default="in", index=True)
    counterparty: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    tax_amount: Mapped[float] = mapped_column(Float, default=0)
    related_doc_no: Mapped[str] = mapped_column(String(32), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FinBill(Base):
    """应收/应付票据（简版）"""

    __tablename__ = "fin_bills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bill_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    # receivable / payable
    bill_kind: Mapped[str] = mapped_column(String(16), default="receivable", index=True)
    counterparty: Mapped[str] = mapped_column(String(128), default="")
    amount: Mapped[float] = mapped_column(Float, default=0)
    due_date: Mapped[str] = mapped_column(String(16), default="")
    # draft / held / settled / void
    status: Mapped[str] = mapped_column(String(24), default="held", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# —— 阶段10：总账与月末 ——


class GlAccount(Base):
    """会计科目"""

    __tablename__ = "gl_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    # asset / liability / equity / cost / income / expense
    category: Mapped[str] = mapped_column(String(16), default="asset", index=True)
    # debit / credit 余额方向
    balance_dir: Mapped[str] = mapped_column(String(8), default="debit")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    balance: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class GlPeriod(Base):
    """会计期间"""

    __tablename__ = "gl_periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period: Mapped[str] = mapped_column(String(8), unique=True, index=True)  # YYYYMM
    # open / closing / closed
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class GlVoucher(Base):
    """记账凭证"""

    __tablename__ = "gl_vouchers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    voucher_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    period: Mapped[str] = mapped_column(String(8), default="", index=True)
    # draft / reviewed / posted / void
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    source_type: Mapped[str] = mapped_column(String(32), default="manual", index=True)
    source_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_no: Mapped[str] = mapped_column(String(32), default="")
    summary: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    posted_by: Mapped[str] = mapped_column(String(64), default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GlVoucherLine(Base):
    __tablename__ = "gl_voucher_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    voucher_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    account_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    account_name: Mapped[str] = mapped_column(String(128), default="")
    debit: Mapped[float] = mapped_column(Float, default=0)
    credit: Mapped[float] = mapped_column(Float, default=0)
    summary: Mapped[str] = mapped_column(String(256), default="")


class FixedAsset(Base):
    """固定资产（简版）"""

    __tablename__ = "fixed_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    original_value: Mapped[float] = mapped_column(Float, default=0)
    residual_rate: Mapped[float] = mapped_column(Float, default=0.05)
    months: Mapped[int] = mapped_column(Integer, default=36)
    accumulated_depr: Mapped[float] = mapped_column(Float, default=0)
    # active / disposed
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class CustomerSupplyOrder(Base):
    """订单物料核实单（客供：对照客户货主库存齐料；齐料闭环，不二次加库存）"""

    __tablename__ = "customer_supply_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cs_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="")
    customer_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    # draft → confirmed →（可选 judged）→ closed；核实齐料闭环
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CustomerSupplyLine(Base):
    """订单物料核实明细"""

    __tablename__ = "customer_supply_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supply_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    material_code: Mapped[str] = mapped_column(String(128), index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    spec: Mapped[str] = mapped_column(String(512), default="")
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    qty: Mapped[float] = mapped_column(Float, default=0)
    pass_qty: Mapped[float] = mapped_column(Float, default=0)
    fail_qty: Mapped[float] = mapped_column(Float, default=0)
    posted_qty: Mapped[float] = mapped_column(Float, default=0)
    returned_qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(256), default="")


class CustomerSupplyReturn(Base):
    """订单物料核实不合格退客户记录"""

    __tablename__ = "customer_supply_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    supply_id: Mapped[int] = mapped_column(Integer, index=True)
    cs_no: Mapped[str] = mapped_column(String(32), default="")
    customer_code: Mapped[str] = mapped_column(String(64), default="")
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="confirmed", index=True)
    total_qty: Mapped[float] = mapped_column(Float, default=0)
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreProductionPlan(Base):
    """预生产计划（工序5：物料入库汇合后 → 正式排产计划前）"""

    __tablename__ = "pre_production_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    # draft → confirmed → released / void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    inbound_hub_status: Mapped[str] = mapped_column(String(24), default="")
    inbound_hub_label: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreProductionPlanLine(Base):
    """预生产计划明细（来自销售订单行）"""

    __tablename__ = "pre_production_plan_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    so_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class SoFinanceRecon(Base):
    """销售订单财务核算对账（工序11终节点）"""

    __tablename__ = "so_finance_recons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recon_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    # open / closed / void
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    ar_amount: Mapped[float] = mapped_column(Float, default=0)
    ar_settled: Mapped[float] = mapped_column(Float, default=0)
    delivery_count: Mapped[int] = mapped_column(Integer, default=0)
    return_count: Mapped[int] = mapped_column(Integer, default=0)
    receipt_nos: Mapped[str] = mapped_column(String(512), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    closed_by: Mapped[str] = mapped_column(String(64), default="")
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductionDispatch(Base):
    """生产派工单（工序7：排产计划确认后 → 线体/班组派工 → 下推生产单）"""

    __tablename__ = "production_dispatches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispatch_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    plan_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    so_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    # draft → confirmed（已生成生产单）/ void
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    work_line: Mapped[str] = mapped_column(String(64), default="")
    work_team: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductionDispatchLine(Base):
    """生产派工明细"""

    __tablename__ = "production_dispatch_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispatch_id: Mapped[int] = mapped_column(Integer, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    plan_line_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    material_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(256), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    due_date: Mapped[str] = mapped_column(String(16), default="")
    bom_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    work_line: Mapped[str] = mapped_column(String(64), default="")
    work_team: Mapped[str] = mapped_column(String(64), default="")
    mo_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mo_no: Mapped[str] = mapped_column(String(32), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")


class OrgDepartment(Base):
    """组织架构 · 部门"""

    __tablename__ = "org_departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="", index=True)
    parent_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    manager: Mapped[str] = mapped_column(String(64), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OrgPosition(Base):
    """组织架构 · 岗位"""

    __tablename__ = "org_positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="", index=True)
    department_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OrgRole(Base):
    """组织架构 · 角色（与登录账号 role 编码对齐）"""

    __tablename__ = "org_roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64), default="", index=True)
    # JSON 数组：菜单 page key，空表示不按页码限制（走角色默认）
    page_keys: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AgentHandoff(Base):
    """订单智能体交接记录（主智能体编排）"""

    __tablename__ = "agent_handoffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    so_id: Mapped[int] = mapped_column(Integer, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    from_agent: Mapped[str] = mapped_column(String(32), default="orchestrator", index=True)
    to_agent: Mapped[str] = mapped_column(String(32), default="", index=True)
    reason: Mapped[str] = mapped_column(String(512), default="")
    step_key: Mapped[str] = mapped_column(String(64), default="")
    suggested_action: Mapped[str] = mapped_column(String(256), default="")
    blocking: Mapped[bool] = mapped_column(Boolean, default=True)
    # open / resolved / superseded
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class SoMaterialLock(Base):
    """销售订单物料锁：齐套运算后手动锁死并扣仓储库存。"""

    __tablename__ = "so_material_locks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lock_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    so_id: Mapped[int] = mapped_column(Integer, index=True)
    so_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    # posted=已锁帐（或历史锁料扣账）；released=已解锁
    status: Mapped[str] = mapped_column(String(16), default="posted", index=True)
    line_count: Mapped[int] = mapped_column(Integer, default=0)
    total_qty: Mapped[float] = mapped_column(Float, default=0)
    locked_by: Mapped[str] = mapped_column(String(64), default="")
    locked_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    released_by: Mapped[str] = mapped_column(String(64), default="")
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    # 锁帐当时齐套结论（落库；解锁后列表回到未运算）
    kit_status: Mapped[str] = mapped_column(String(32), default="")
    kit_status_label: Mapped[str] = mapped_column(String(32), default="")
    kit_shortage_count: Mapped[int] = mapped_column(Integer, default=0)
    # 锁帐前运算快照 JSON（明细+状态；已锁后展示此快照，不再实时重算）
    kit_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 本锁单覆盖的销售订单行 id（JSON 数组）；空=历史整单锁
    so_line_ids_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class SoMaterialLockLine(Base):
    """销售订单锁料明细（扣账行）"""

    __tablename__ = "so_material_lock_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lock_id: Mapped[int] = mapped_column(Integer, index=True)
    material_id: Mapped[int] = mapped_column(Integer, index=True)
    material_code: Mapped[str] = mapped_column(String(128), default="")
    material_name: Mapped[str] = mapped_column(String(256), default="")
    owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    process: Mapped[str] = mapped_column(String(64), default="")
    movement_ref: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")


# ─── PCBA SOP 扫码域（料卷 / SN / 过站 / 事件）────────────────────────────────


class MaterialLot(Base):
    """料卷/料盘（LOT 条码）"""

    __tablename__ = "material_lots"
    __table_args__ = (UniqueConstraint("lot_barcode", name="uq_material_lots_barcode"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lot_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    lot_barcode: Mapped[str] = mapped_column(String(64), index=True)
    material_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(128), default="")
    qty_initial: Mapped[float] = mapped_column(Float, default=0)
    qty_remain: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    # open / closed / quarantine / available / reserved / consumed / empty
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    inbound_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    warehouse: Mapped[str] = mapped_column(String(64), default="")
    location: Mapped[str] = mapped_column(String(64), default="")
    supplier_lot: Mapped[str] = mapped_column(String(64), default="")
    mfg_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ScanPickDoc(Base):
    """扫码领料单头（warehouse_issue 场景）"""

    __tablename__ = "scan_pick_docs"
    __table_args__ = (UniqueConstraint("doc_no", name="uq_scan_pick_docs_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_no: Mapped[str] = mapped_column(String(32), index=True)
    work_order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    wo_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    # open / picking / closed / cancelled
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class ScanPickLine(Base):
    """扫码领料明细"""

    __tablename__ = "scan_pick_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pick_doc_id: Mapped[int] = mapped_column(Integer, index=True)
    material_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    material_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    material_name: Mapped[str] = mapped_column(String(128), default="")
    qty_required: Mapped[float] = mapped_column(Float, default=0)
    qty_picked: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(16), default="PCS")
    # pending / partial / done
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)


class PcbaSn(Base):
    """PCBA 单板序列号"""

    __tablename__ = "pcba_sns"
    __table_args__ = (UniqueConstraint("sn", name="uq_pcba_sns_sn"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sn: Mapped[str] = mapped_column(String(64), index=True)
    sn_barcode: Mapped[str] = mapped_column(String(64), default="", index=True)
    work_order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    wo_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    product_code: Mapped[str] = mapped_column(String(64), default="")
    product_name: Mapped[str] = mapped_column(String(128), default="")
    # created / wip / fail / pass / hold / completed / scrapped
    status: Mapped[str] = mapped_column(String(24), default="created", index=True)
    current_station: Mapped[str] = mapped_column(String(64), default="")
    last_result: Mapped[str] = mapped_column(String(16), default="")
    passed_stations: Mapped[str] = mapped_column(Text, default="")  # JSON list
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SnProcessLog(Base):
    """SN 过站日志"""

    __tablename__ = "sn_process_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sn_id: Mapped[int] = mapped_column(Integer, index=True)
    sn: Mapped[str] = mapped_column(String(64), index=True)
    work_order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    wo_no: Mapped[str] = mapped_column(String(32), default="")
    station_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    station_name: Mapped[str] = mapped_column(String(64), default="")
    # PASS / FAIL / SKIP / REWORK
    result: Mapped[str] = mapped_column(String(16), default="PASS", index=True)
    operator: Mapped[str] = mapped_column(String(64), default="")
    device_id: Mapped[str] = mapped_column(String(64), default="")
    defect_code: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")
    scanned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BarcodePrintRecord(Base):
    """资材条码打印记录（景立创条码 / 客供条码 Excel 行）。"""

    __tablename__ = "barcode_print_records"
    __table_args__ = (
        UniqueConstraint(
            "source_type",
            "machine_code",
            "source_file",
            "sheet_name",
            "row_no",
            name="uq_barcode_print_row",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # jlc_print | customer_supply | manual
    source_type: Mapped[str] = mapped_column(String(24), default="jlc_print", index=True)
    machine_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    source_file: Mapped[str] = mapped_column(String(256), default="", index=True)
    sheet_name: Mapped[str] = mapped_column(String(64), default="")
    row_no: Mapped[int] = mapped_column(Integer, default=0)
    order_no: Mapped[str] = mapped_column(String(128), default="", index=True)
    # 映射到 EMS 采购单/外部 PO（可空，待人工或规则关联）
    purchase_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    pcba_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    model_name: Mapped[str] = mapped_column(String(256), default="")
    bom_version: Mapped[str] = mapped_column(String(64), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)
    seq_start: Mapped[str] = mapped_column(String(128), default="")
    seq_end: Mapped[str] = mapped_column(String(128), default="")
    printed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    picker: Mapped[str] = mapped_column(String(64), default="")
    picked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reprint_note: Mapped[str] = mapped_column(String(512), default="")
    arrived: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    arrived_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(512), default="")
    # ok | no_range | bad_range | skipped
    parse_status: Mapped[str] = mapped_column(String(24), default="ok", index=True)
    parse_message: Mapped[str] = mapped_column(String(256), default="")
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BarcodeBindRange(Base):
    """条码区间 → 订单号（供 ICT/AOI 挂单）。"""

    __tablename__ = "barcode_bind_ranges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    print_record_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(24), default="jlc_print", index=True)
    machine_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    order_no: Mapped[str] = mapped_column(String(128), default="", index=True)
    purchase_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    pcba_code: Mapped[str] = mapped_column(String(128), default="")
    model_code: Mapped[str] = mapped_column(String(128), default="")
    barcode_prefix: Mapped[str] = mapped_column(String(96), default="", index=True)
    seq_from: Mapped[int] = mapped_column(BigInteger, default=0)
    seq_to: Mapped[int] = mapped_column(BigInteger, default=0)
    seq_width: Mapped[int] = mapped_column(Integer, default=0)
    seq_suffix: Mapped[str] = mapped_column(String(16), default="")
    seq_start_raw: Mapped[str] = mapped_column(String(128), default="")
    seq_end_raw: Mapped[str] = mapped_column(String(128), default="")
    laser_batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScanEvent(Base):
    """统一扫码事件（审计/追溯）"""

    __tablename__ = "scan_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    scene: Mapped[str] = mapped_column(String(32), default="", index=True)
    barcode_raw: Mapped[str] = mapped_column(String(128), default="")
    barcode_type: Mapped[str] = mapped_column(String(16), default="")
    work_order_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    wo_no: Mapped[str] = mapped_column(String(32), default="", index=True)
    sn: Mapped[str] = mapped_column(String(64), default="", index=True)
    lot_barcode: Mapped[str] = mapped_column(String(64), default="", index=True)
    station_code: Mapped[str] = mapped_column(String(64), default="")
    # ok / reject / error
    outcome: Mapped[str] = mapped_column(String(16), default="ok", index=True)
    message: Mapped[str] = mapped_column(String(256), default="")
    operator: Mapped[str] = mapped_column(String(64), default="")
    device_id: Mapped[str] = mapped_column(String(64), default="")
    payload_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class QaMonthlySyncFile(Base):
    """文控月度品质报表：已同步源文件（按相对路径去重，mtime/size 变化则重解析）。"""

    __tablename__ = "qa_monthly_sync_files"
    __table_args__ = (UniqueConstraint("rel_path", name="ux_qa_monthly_sync_files_rel"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rel_path: Mapped[str] = mapped_column(String(512), default="")
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)  # YYYY-MM
    report_type: Mapped[int] = mapped_column(Integer, default=0, index=True)  # 1..9
    filename: Mapped[str] = mapped_column(String(256), default="")
    file_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="ok", index=True)  # ok/skipped/error
    message: Mapped[str] = mapped_column(String(512), default="")
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class QaMonthlySyncRun(Base):
    """月报同步运行记录。"""

    __tablename__ = "qa_monthly_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), default="scheduler")  # scheduler/manual
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)  # 空=自动当月优先
    scanned: Mapped[int] = mapped_column(Integer, default=0)
    parsed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(String(512), default="")


class QaLotInspectRecord(Base):
    """月报类型 4 IPQC / 7 DIP QA：批检明细。"""

    __tablename__ = "qa_lot_inspect_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_file_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)
    report_type: Mapped[int] = mapped_column(Integer, default=4, index=True)
    sheet_name: Mapped[str] = mapped_column(String(64), default="")
    process_name: Mapped[str] = mapped_column(String(64), default="", index=True)
    inspect_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    customer_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    order_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    board_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    env_status: Mapped[str] = mapped_column(String(32), default="")
    order_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    submit_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sample_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    judge: Mapped[str] = mapped_column(String(16), default="", index=True)  # OK/NG
    defect_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    defect_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    defect_desc: Mapped[str] = mapped_column(String(512), default="")
    station: Mapped[str] = mapped_column(String(64), default="")
    inspector: Mapped[str] = mapped_column(String(64), default="")
    confirmer: Mapped[str] = mapped_column(String(64), default="")
    rework_times: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    line_name: Mapped[str] = mapped_column(String(64), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class QaRepairRecord(Base):
    """月报类型 8：功能维修（条码级）。"""

    __tablename__ = "qa_repair_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_file_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)
    repair_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    customer_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    barcode: Mapped[str] = mapped_column(String(64), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fault_desc: Mapped[str] = mapped_column(String(512), default="")
    analysis: Mapped[str] = mapped_column(String(512), default="")
    fault_category: Mapped[str] = mapped_column(String(64), default="", index=True)
    responsibility: Mapped[str] = mapped_column(String(64), default="", index=True)
    repairer: Mapped[str] = mapped_column(String(64), default="")
    board_category: Mapped[str] = mapped_column(String(64), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class QaEventRecord(Base):
    """月报类型 5 制程异常 / 9 IPQC 巡检。"""

    __tablename__ = "qa_event_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_file_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    year_month: Mapped[str] = mapped_column(String(7), default="", index=True)
    report_type: Mapped[int] = mapped_column(Integer, default=5, index=True)  # 5 or 9
    event_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    customer_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    model_code: Mapped[str] = mapped_column(String(128), default="", index=True)
    order_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    dept: Mapped[str] = mapped_column(String(64), default="", index=True)
    line_name: Mapped[str] = mapped_column(String(64), default="")
    reporter: Mapped[str] = mapped_column(String(64), default="")
    owner: Mapped[str] = mapped_column(String(64), default="")
    analysis: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProdLineDayRoster(Base):
    """生产战场：某日某班次某线体的排班头（编制、班组长）。"""

    __tablename__ = "prod_line_day_rosters"
    __table_args__ = (
        UniqueConstraint("work_date", "shift", "line_no", name="uq_prod_line_day_roster"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_date: Mapped[str] = mapped_column(String(16), index=True)  # YYYY-MM-DD
    shift: Mapped[str] = mapped_column(String(16), default="day", index=True)  # day|night
    line_no: Mapped[str] = mapped_column(String(128), index=True)
    headcount_plan: Mapped[int] = mapped_column(Integer, default=0)
    leader_employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    remark: Mapped[str] = mapped_column(String(256), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProdLineDayMember(Base):
    """生产战场：某日某班次某线体在岗名单。"""

    __tablename__ = "prod_line_day_members"
    __table_args__ = (
        UniqueConstraint(
            "work_date", "shift", "line_no", "employee_id", name="uq_prod_line_day_member"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_date: Mapped[str] = mapped_column(String(16), index=True)
    shift: Mapped[str] = mapped_column(String(16), default="day", index=True)
    line_no: Mapped[str] = mapped_column(String(128), index=True)
    employee_id: Mapped[int] = mapped_column(Integer, index=True)
    role: Mapped[str] = mapped_column(String(16), default="worker")  # worker|leader
    source: Mapped[str] = mapped_column(String(16), default="manual")  # roster_sync|manual
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProdLineStop(Base):
    """生产战场：停线事态（人工确认；异常不等于自动停线）。"""

    __tablename__ = "prod_line_stops"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_date: Mapped[str] = mapped_column(String(16), index=True)
    shift: Mapped[str] = mapped_column(String(16), default="day", index=True)
    line_no: Mapped[str] = mapped_column(String(128), index=True)
    so_no: Mapped[str] = mapped_column(String(64), default="")
    mo_no: Mapped[str] = mapped_column(String(64), default="")
    reason: Mapped[str] = mapped_column(String(512), default="")
    level: Mapped[str] = mapped_column(String(16), default="stop")  # warn|stop
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|released
    opened_by: Mapped[str] = mapped_column(String(64), default="")
    released_by: Mapped[str] = mapped_column(String(64), default="")
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str] = mapped_column(String(256), default="")


class EngStdWorkHour(Base):
    """工程标准工时（客户产能表机型行）：供查询维护，并给 PMC 排线带出标产/人数。"""

    __tablename__ = "eng_std_work_hours"
    __table_args__ = (
        UniqueConstraint(
            "customer_code",
            "model_key",
            "source_file",
            name="uq_eng_std_wh_cust_model_file",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    model_name: Mapped[str] = mapped_column(String(512), default="", index=True)
    model_key: Mapped[str] = mapped_column(String(256), default="", index=True)
    plugin_heads: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    qc_heads: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    oven_heads: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    std_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 工时(秒/件等，按表)
    post_solder_heads: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    upc_per_hour: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 每小时产能=标产
    total_heads: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # 总人数
    line_body: Mapped[str] = mapped_column(String(128), default="")
    solder_paste_g: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    img_t_path: Mapped[str] = mapped_column(String(512), default="")
    img_b_path: Mapped[str] = mapped_column(String(512), default="")
    img_t_name: Mapped[str] = mapped_column(String(256), default="")
    img_b_name: Mapped[str] = mapped_column(String(256), default="")
    source_file: Mapped[str] = mapped_column(String(256), default="", index=True)
    source_mtime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source_row: Mapped[int] = mapped_column(Integer, default=0)
    extra_json: Mapped[str] = mapped_column(Text, default="")
    remark: Mapped[str] = mapped_column(String(512), default="")
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EngWorkInstruction(Base):
    """工程作业指导书：视频/机型绑定，步骤可编辑，供出初稿。"""

    __tablename__ = "eng_work_instructions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), default="")
    customer_code: Mapped[str] = mapped_column(String(32), default="", index=True)
    model_name: Mapped[str] = mapped_column(String(512), default="", index=True)
    model_key: Mapped[str] = mapped_column(String(256), default="", index=True)
    process_name: Mapped[str] = mapped_column(String(128), default="")
    video_path: Mapped[str] = mapped_column(String(512), default="")
    video_name: Mapped[str] = mapped_column(String(256), default="")
    video_duration_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft")
    remark: Mapped[str] = mapped_column(String(512), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EngWorkInstructionStep(Base):
    """作业指导书步骤行（开始/结束秒、说明、关键帧）。"""

    __tablename__ = "eng_work_instruction_steps"
    __table_args__ = (
        UniqueConstraint("doc_id", "step_no", name="uq_eng_wi_step_doc_no"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[int] = mapped_column(Integer, index=True)
    step_no: Mapped[int] = mapped_column(Integer, default=1)
    start_sec: Mapped[float] = mapped_column(Float, default=0)
    end_sec: Mapped[float] = mapped_column(Float, default=0)
    duration_sec: Mapped[float] = mapped_column(Float, default=0)
    step_label: Mapped[str] = mapped_column(String(256), default="")
    step_desc: Mapped[str] = mapped_column(Text, default="")
    key_action: Mapped[str] = mapped_column(String(256), default="")
    img_start_path: Mapped[str] = mapped_column(String(512), default="")
    img_end_path: Mapped[str] = mapped_column(String(512), default="")
    img_ref_path: Mapped[str] = mapped_column(String(512), default="")
    remark: Mapped[str] = mapped_column(String(256), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
