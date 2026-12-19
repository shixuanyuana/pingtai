def test_api_case(case, report_executor, test_data):
    """The worker supplies test_data as a fixture; report_executor performs preflight first."""
    result = report_executor(case)
    assert result["status"] == "passed", result.get("error") or "接口响应或断言未通过，查看请求响应与断言明细"
