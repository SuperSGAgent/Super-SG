import type { Metadata } from "next";
import { OwnerListingIntake } from "@/components/owner-listing-intake";
import { PageHeader } from "@/components/page-header";

export const metadata: Metadata = { title: "List a property" };

export default function ListPropertyPage() {
  return <div className="space-y-5">
    <PageHeader eyebrow="Owner workspace" title="通过对话发布房源" description="描述房源、使用语音输入并上传图片或视频；确认结构化资料后再写入数据库。" />
    <OwnerListingIntake />
  </div>;
}
