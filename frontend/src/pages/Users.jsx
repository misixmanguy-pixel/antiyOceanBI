import React, { useState } from "react";
import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Drawer, Form, Input, Modal, Select, Space, Switch, Table, Tag, message } from "antd";
import { accountsApi, authApi } from "../api/modules";

export default function Users() {
  const [createOpen, setCreateOpen] = useState(false);
  const [permUser, setPermUser] = useState(null);
  const [permForm] = Form.useForm();
  const limitPages = Form.useWatch("limit_pages", permForm);
  const limitAccounts = Form.useWatch("limit_accounts", permForm);
  const qc = useQueryClient();

  const { data: usersData } = useQuery({ queryKey: ["users"], queryFn: authApi.listUsers });
  const { data: templates } = useQuery({ queryKey: ["role-templates"], queryFn: authApi.listRoleTemplates });
  const { data: accts } = useQuery({ queryKey: ["accounts"], queryFn: accountsApi.list });
  const { data: me } = useQuery({ queryKey: ["me-catalog"], queryFn: authApi.me });

  const createMut = useMutation({
    mutationFn: authApi.createUser,
    onSuccess: () => {
      message.success("成员已创建（首次登录需改密）");
      setCreateOpen(false);
      qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (e) => message.error(e.message),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, data }) => authApi.updateUser(id, data),
    onSuccess: () => {
      message.success("权限已保存");
      setPermUser(null);
      qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (e) => message.error(e.message),
  });

  const unlockMut = useMutation({
    mutationFn: authApi.unlockUser,
    onSuccess: () => {
      message.success("账号已解锁");
      qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (e) => message.error(e.message),
  });

  const pageOptions = Object.entries(me?.page_catalog || {}).map(([k, v]) => ({ label: v, value: k }));
  const acctOptions = (accts?.items || []).map((a) => ({ label: a.internal_name || a.advertiser_name, value: a.id }));

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Card size="small">
        <Space style={{ width: "100%", justifyContent: "space-between" }}>
          <Space>
            <span>内置权限模板：</span>
            {(templates?.items || []).map((t) => (
              <Tag key={t.id} color="blue">{t.name} ({t.role})</Tag>
            ))}
          </Space>
          <Button type="primary" size="small" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建成员
          </Button>
        </Space>
      </Card>

      <Table
        size="small"
        rowKey="id"
        dataSource={usersData?.items || []}
        columns={[
          { title: "邮箱", dataIndex: "email" },
          { title: "显示名", dataIndex: "display_name" },
          { title: "角色", dataIndex: "role", render: (v) => <Tag color={v === "admin" ? "red" : v === "viewer" ? "default" : "blue"}>{v}</Tag> },
          {
            title: "页面权限",
            dataIndex: "perm_pages",
            render: (v, r) => (r.role === "admin" || v === null ? "全部页面" : `${v.length} 个页面`),
          },
          {
            title: "账号范围",
            dataIndex: "perm_accounts",
            render: (v, r) => (r.role === "admin" || v === null ? "全部账号" : `${v.length} 个账号`),
          },
          {
            title: "操作",
            render: (_v, r) => (
              <Space size={6}>
                {r.role !== "admin" && (
                  <Button
                    size="small"
                    onClick={() => {
                      setPermUser(r);
                      permForm.setFieldsValue({
                        role: r.role,
                        limit_pages: r.perm_pages !== null,
                        perm_pages: r.perm_pages || [],
                        limit_accounts: r.perm_accounts !== null,
                        perm_accounts: r.perm_accounts || [],
                      });
                    }}
                  >
                    配置页面/账号权限
                  </Button>
                )}
                {r.locked_until && (
                  <Button size="small" onClick={() => unlockMut.mutate(r.id)}>
                    解锁
                  </Button>
                )}
              </Space>
            ),
          },
        ]}
      />

      <Modal title="新建成员账号" open={createOpen} footer={null} onCancel={() => setCreateOpen(false)}>
        <Form layout="vertical" initialValues={{ role: "member" }} onFinish={createMut.mutate}>
          <Form.Item name="email" label="邮箱" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="display_name" label="姓名"><Input /></Form.Item>
          <Form.Item name="password" label="初始密码 (≥8位含字母数字)" rules={[{ required: true }]}><Input.Password /></Form.Item>
          <Form.Item name="role_template_id" label="套用模板 (可选)">
            <Select allowClear options={(templates?.items || []).map((t) => ({ label: `${t.name} (${t.role})`, value: t.id }))} />
          </Form.Item>
          <Form.Item name="role" label="角色">
            <Select options={[{ label: "运营成员 (member)", value: "member" }, { label: "只读分析 (viewer)", value: "viewer" }, { label: "管理员 (admin)", value: "admin" }]} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={createMut.isPending}>创建成员</Button>
        </Form>
      </Modal>

      <Drawer
        title={`配置权限：${permUser?.display_name || ""}`}
        open={Boolean(permUser)}
        onClose={() => setPermUser(null)}
        width={420}
      >
        <Form
          form={permForm}
          layout="vertical"
          onFinish={(vals) => {
            updateMut.mutate({
              id: permUser.id,
              data: {
                role: vals.role,
                perm_pages: vals.limit_pages ? vals.perm_pages || [] : null,
                perm_accounts: vals.limit_accounts ? vals.perm_accounts || [] : null,
              },
            });
          }}
        >
          <Form.Item name="role" label="能力角色">
            <Select options={[{ label: "运营成员", value: "member" }, { label: "只读分析", value: "viewer" }]} />
          </Form.Item>
          <Form.Item name="limit_pages" label="限制功能页面（关闭则授权全部页面）" valuePropName="checked">
            <Switch checkedChildren="按页面限制" unCheckedChildren="全部页面" />
          </Form.Item>
          <Form.Item name="perm_pages" label="授权页面 (正交维度1)">
            <Select className="perm-pages-select" mode="multiple" disabled={!limitPages} options={pageOptions} />
          </Form.Item>
          <Form.Item name="limit_accounts" label="限制广告账户范围（关闭则授权全部账号）" valuePropName="checked">
            <Switch checkedChildren="按账户限制" unCheckedChildren="全部账号" />
          </Form.Item>
          <Form.Item name="perm_accounts" label="授权广告账号 (正交维度2)">
            <Select className="perm-accounts-select" mode="multiple" disabled={!limitAccounts} options={acctOptions} />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={updateMut.isPending}>
            保存权限
          </Button>
        </Form>
      </Drawer>
    </Space>
  );
}
