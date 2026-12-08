import React, { useState } from "react";
import { LockOutlined, MailOutlined, RocketOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Divider, Form, Input, Typography } from "antd";
import { useNavigate } from "react-router-dom";
import { isStaticDemoActive } from "../api/client";
import { useAuth } from "../store/AuthContext";

export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [errorMsg, setErrorMsg] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const onFinish = async (values) => {
    setErrorMsg("");
    setSubmitting(true);
    try {
      const user = await login(values.email, values.password);
      if (user.must_change_password) {
        navigate("/change-password", { replace: true });
      } else {
        navigate("/", { replace: true });
      }
    } catch (err) {
      setErrorMsg(err.message || "登录失败");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div style={{ height: "100vh", display: "flex", alignItems: "center", justifyContent: "center", background: "#0f172a" }}>
      <Card style={{ width: 380, borderRadius: 10 }}>
        <Typography.Title level={4} style={{ marginBottom: 4, textAlign: "center" }}>
          antiyOceanBI
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ textAlign: "center", marginBottom: 20 }}>
          巨量引擎 · 巨量千川全链路 BI 与自动化投放台
        </Typography.Paragraph>
        {errorMsg && <Alert type="error" showIcon message={errorMsg} style={{ marginBottom: 16 }} />}
        <Form layout="vertical" onFinish={onFinish}>
          <Form.Item name="email" label="邮箱" rules={[{ required: true, message: "请输入邮箱" }]}>
            <Input className="login-email-input" prefix={<MailOutlined />} placeholder="name@company.com" />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true, message: "请输入密码" }]}>
            <Input.Password className="login-password-input" prefix={<LockOutlined />} placeholder="请输入密码" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting} className="login-submit-btn">
            登录
          </Button>
        </Form>
        {isStaticDemoActive() && (
          <>
            <Divider plain style={{ fontSize: 12, color: "#888" }}>
              GitHub Pages 公开体验沙盒
            </Divider>
            <Button
              block
              icon={<RocketOutlined />}
              loading={submitting}
              onClick={() => onFinish({ email: "admin@antiy.local", password: "AdminPass123" })}
            >
              一键进入在线沙盒演示
            </Button>
          </>
        )}
      </Card>
    </div>
  );
}
