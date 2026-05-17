"""
CRM/OA企业工具模块

本模块实现Agent可调用的企业系统查询工具，包括CRM和OA考勤。

工具列表：
- CRMTool: CRM系统查询工具
  - 订单查询：根据订单ID查询订单状态和详情
  - 客户查询：根据客户名称查询客户信息
  - 销售汇总：查询销售数据汇总

- OAAttendanceTool: OA考勤查询工具
  - 考勤记录：查询员工考勤数据
  - 请假信息：查询员工请假记录
  - 加班数据：查询员工加班统计

注意：当前为模拟数据，生产环境应替换为真实API调用
"""

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


class CRMTool(BaseTool):
    """
    CRM查询工具 - 查询CRM系统销售数据和客户信息

    模拟CRM系统接口，提供订单查询和客户信息查询功能。
    生产环境中应替换为真实的CRM系统API调用。
    """

    @property
    def name(self) -> str:
        return "crm_sales"

    @property
    def description(self) -> str:
        return "查询CRM系统的销售数据、订单信息和客户信息"

    def execute(self, **kwargs) -> Dict[str, Any]:
        query_type = kwargs.get("query_type", "order")
        order_id = kwargs.get("order_id", "")
        customer_name = kwargs.get("customer_name", "")

        try:
            if query_type == "order" and order_id:
                return self._query_order(order_id)
            elif query_type == "customer" and customer_name:
                return self._query_customer(customer_name)
            elif query_type == "sales_summary":
                return self._query_sales_summary()
            else:
                return {"success": False, "result": "请提供有效的查询参数", "error": "invalid_params"}
        except Exception as e:
            logger.error("CRM query failed: %s", str(e))
            return {"success": False, "result": f"CRM查询失败: {str(e)}", "error": str(e)}

    @staticmethod
    def _query_order(order_id: str) -> Dict[str, Any]:
        statuses = ["已完成", "处理中", "已发货", "待付款"]
        products = ["企业版许可证", "专业版订阅", "标准版服务", "定制开发服务"]
        return {
            "success": True,
            "result": {
                "order_id": order_id,
                "status": random.choice(statuses),
                "product": random.choice(products),
                "amount": f"¥{random.randint(10000, 500000):,}",
                "order_date": (datetime.now(timezone.utc) - timedelta(days=random.randint(1, 30))).strftime("%Y-%m-%d"),
                "customer": f"客户{random.randint(1000, 9999)}",
            },
        }

    @staticmethod
    def _query_customer(customer_name: str) -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "name": customer_name,
                "level": random.choice(["VIP", "普通", "重点"]),
                "total_orders": random.randint(5, 50),
                "total_amount": f"¥{random.randint(100000, 5000000):,}",
                "contact": f"联系人{random.randint(1, 100)}",
                "last_order_date": (datetime.now(timezone.utc) - timedelta(days=random.randint(1, 90))).strftime("%Y-%m-%d"),
            },
        }

    @staticmethod
    def _query_sales_summary() -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "period": "本月",
                "total_revenue": f"¥{random.randint(1000000, 10000000):,}",
                "order_count": random.randint(100, 500),
                "new_customers": random.randint(10, 50),
                "avg_order_value": f"¥{random.randint(20000, 100000):,}",
            },
        }


class OAAttendanceTool(BaseTool):
    """
    OA考勤查询工具 - 查询OA系统考勤数据

    模拟OA系统接口，提供考勤记录查询功能。
    """

    @property
    def name(self) -> str:
        return "oa_attendance"

    @property
    def description(self) -> str:
        return "查询OA系统的考勤记录、请假信息和加班数据"

    def execute(self, **kwargs) -> Dict[str, Any]:
        query_type = kwargs.get("query_type", "attendance")
        employee_name = kwargs.get("employee_name", "")
        date = kwargs.get("date", "")

        try:
            if query_type == "attendance":
                return self._query_attendance(employee_name, date)
            elif query_type == "leave":
                return self._query_leave(employee_name)
            elif query_type == "overtime":
                return self._query_overtime(employee_name)
            else:
                return {"success": False, "result": "不支持的查询类型", "error": "invalid_query_type"}
        except Exception as e:
            logger.error("OA query failed: %s", str(e))
            return {"success": False, "result": f"OA查询失败: {str(e)}", "error": str(e)}

    @staticmethod
    def _query_attendance(employee_name: str, date: str) -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "employee": employee_name or "张三",
                "date": date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "check_in": "09:00",
                "check_out": "18:30",
                "status": random.choice(["正常", "迟到", "早退", "正常"]),
                "work_hours": f"{random.randint(7, 10)}.{random.randint(0, 9)}小时",
            },
        }

    @staticmethod
    def _query_leave(employee_name: str) -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "employee": employee_name or "张三",
                "remaining_annual_leave": random.randint(3, 15),
                "remaining_sick_leave": random.randint(1, 10),
                "pending_requests": random.randint(0, 3),
            },
        }

    @staticmethod
    def _query_overtime(employee_name: str) -> Dict[str, Any]:
        return {
            "success": True,
            "result": {
                "employee": employee_name or "张三",
                "month_overtime_hours": random.randint(5, 40),
                "week_overtime_hours": random.randint(0, 15),
            },
        }
