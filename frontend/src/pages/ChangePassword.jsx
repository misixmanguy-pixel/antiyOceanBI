import React, { useState } from "react";
import { Alert, Button, Card, Form, Input, Typography, message } from "antd";
import { useNavigate } from "react-router-dom";
import { authApi } from "../api/modules";
import { useAuth } from "../store/AuthContext";

export default function ChangePassword() {
  const { refreshMe } = useAuth();
  const navigate = useNavigate();
  const [err, setErr] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const onFinish = async (vals) => {
    setErr("");
    setSubmitting(true);
    try {
      await authApi.changePassword(vals);
      message.success("密码已更新");
      await refreshMe();
      navigate("/", { replace: true });
    } catch (e) {
      setErr(e.message || "修改失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div style={{ height: "100vh", display: "flex", alignItems: "center", justifyContent: "center", background: "#f5f7fa" }}>
      <Card style={{ width: 400 }}>
        <Typography.Title level={4}>修改密码</Typography.Title>
        <Typography.Paragraph type="secondary">
          为保障账户安全，首次登录或重置密码后必须设置至少 8 位且包含字母与数字的新密码。
        </Typography.Paragraph>
        {err && <Alert type="error" message={err} style={{ marginBottom: 12 }} />}
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item name="old_password" label="原密码" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="new_password" label="新密码" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            确认修改
          </Button>
        </Form>
      </Card>
    </div>
  );
}
