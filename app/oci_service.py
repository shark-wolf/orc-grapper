import oci

from app.config import AppConfig


class OciService:
    def __init__(self, app_cfg: AppConfig):
        self.app_cfg = app_cfg
        self.oci_cfg = app_cfg.to_oci_dict()
        oci.config.validate_config(self.oci_cfg)
        self.compartment_id = self.oci_cfg["tenancy"]

        self.identity = oci.identity.IdentityClient(self.oci_cfg)
        self.compute = oci.core.ComputeClient(
            self.oci_cfg, retry_strategy=oci.retry.NoneRetryStrategy()
        )
        self.vnet = oci.core.VirtualNetworkClient(self.oci_cfg)
        self.block = oci.core.BlockstorageClient(self.oci_cfg)

    def find_existing_a1(self):
        instances = oci.pagination.list_call_get_all_results(
            self.compute.list_instances, self.compartment_id
        ).data
        for inst in instances:
            if (
                inst.shape == "VM.Standard.A1.Flex"
                and inst.lifecycle_state not in ("TERMINATED", "TERMINATING")
            ):
                return inst
        return None

    def preflight_check(self, log_fn) -> dict:
        """环境体检：校验家乡区、可用区、子网、镜像、200GB 免费存储余量与现有实例"""
        subs = self.identity.list_region_subscriptions(self.compartment_id).data
        home = next((s for s in subs if s.is_home_region), None)
        home_region = home.region_name if home else self.oci_cfg["region"]
        log_fn(f"租户家乡区域：{home_region}（当前配置：{self.oci_cfg['region']}）")
        if self.oci_cfg["region"] != home_region:
            raise ValueError(
                f"当前填写的 region ({self.oci_cfg['region']}) 不是家乡区域 ({home_region})，"
                "纯免费账号仅支持在家乡区域创建永久免费实例，请修正 region。"
            )
        if home_region == "ap-chuncheon-1":
            log_fn("⚠️ 提示：韩国春川（ap-chuncheon-1）官方已限制 Always Free A1 创建。", "WARN")

        ads = self.identity.list_availability_domains(self.compartment_id).data
        ad_names = [a.name for a in ads]
        if not ad_names:
            raise ValueError("未查询到任何可用区（Availability Domain）。")
        log_fn(f"可用区列表：{' / '.join(ad_names)}")

        subnets = oci.pagination.list_call_get_all_results(
            self.vnet.list_subnets, self.compartment_id
        ).data
        public_subnets = [s for s in subnets if not s.prohibit_public_ip_on_vnic]
        if not public_subnets:
            raise ValueError("未找到公网子网！请先在甲骨文控制台使用向导创建一个带公网子网的 VCN。")
        log_fn(f"找到 {len(public_subnets)} 个可用公网子网。")

        os_name, os_ver = self.app_cfg.get_os_filter()
        images = self.compute.list_images(
            compartment_id=self.compartment_id,
            operating_system=os_name,
            operating_system_version=os_ver,
            shape="VM.Standard.A1.Flex",
            sort_by="TIMECREATED",
            sort_order="DESC",
        ).data
        if not images:
            raise ValueError(f"未找到 {os_name} {os_ver} (ARM) 镜像。")
        chosen_img = next(
            (img for img in images if "Minimal" not in (img.display_name or "")),
            images[0],
        )
        log_fn(f"目标镜像：{chosen_img.display_name}")

        used_gb = 0
        for ad in ad_names:
            bvs = oci.pagination.list_call_get_all_results(
                self.block.list_boot_volumes,
                availability_domain=ad,
                compartment_id=self.compartment_id,
            ).data
            for v in bvs:
                if v.lifecycle_state not in ("TERMINATED", "TERMINATING"):
                    used_gb += int(v.size_in_gbs or 0)
        vols = oci.pagination.list_call_get_all_results(
            self.block.list_volumes,
            compartment_id=self.compartment_id,
        ).data
        for v in vols:
            if v.lifecycle_state not in ("TERMINATED", "TERMINATING"):
                used_gb += int(v.size_in_gbs or 0)
        log_fn(
            f"块/引导存储占用：{used_gb} GB / 200 GB（本次计划申请 {self.app_cfg.boot_volume_gb} GB）"
        )

        attempts = []
        for label, ocpus, mem_gb in self.app_cfg.get_shape_queue():
            for ad in ad_names:
                subnet = next((s for s in public_subnets if not s.availability_domain), None)
                if not subnet:
                    subnet = next((s for s in public_subnets if s.availability_domain == ad), None)
                if subnet:
                    attempts.append(
                        {
                            "ad": ad,
                            "label": label,
                            "ocpus": ocpus,
                            "mem_gb": mem_gb,
                            "subnet_id": subnet.id,
                        }
                    )
        if not attempts:
            raise ValueError("现有公网子网与可用区均不匹配，请在控制台新建区域级公网子网。")

        existing = self.find_existing_a1()
        if existing:
            log_fn(f"发现已有 A1 实例：{existing.display_name}（状态：{existing.lifecycle_state}）")
        elif used_gb + self.app_cfg.boot_volume_gb > 200:
            raise ValueError(
                f"当前已用存储 {used_gb} GB + 计划引导卷 {self.app_cfg.boot_volume_gb} GB > 200 GB 免费上限，"
                "请调小引导卷大小或先清理闲置磁盘。"
            )

        return {
            "home_region": home_region,
            "ad_names": ad_names,
            "image_id": chosen_img.id,
            "image_name": chosen_img.display_name,
            "used_gb": used_gb,
            "attempts": attempts,
            "existing": existing,
        }

    def launch_instance(self, attempt: dict, image_id: str, ssh_pub_text: str):
        details = oci.core.models.LaunchInstanceDetails(
            availability_domain=attempt["ad"],
            compartment_id=self.compartment_id,
            display_name=self.app_cfg.display_name.strip() or "a1-01",
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                ocpus=attempt["ocpus"], memory_in_gbs=attempt["mem_gb"]
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(
                subnet_id=attempt["subnet_id"], assign_public_ip=True
            ),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                image_id=image_id, boot_volume_size_in_gbs=self.app_cfg.boot_volume_gb
            ),
            metadata={"ssh_authorized_keys": ssh_pub_text},
        )
        return self.compute.launch_instance(details).data

    def get_public_ip(self, instance_id: str) -> str:
        attachments = self.compute.list_vnic_attachments(
            compartment_id=self.compartment_id, instance_id=instance_id
        ).data
        if not attachments:
            return ""
        vnic = self.vnet.get_vnic(attachments[0].vnic_id).data
        return vnic.public_ip or ""
