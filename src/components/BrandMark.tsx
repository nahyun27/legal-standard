import Image from 'next/image';
import logo from '@/assets/logo-mark.png';

// 브랜드 로고(저울 든 사람 + 둥근 고리). 원본은 docs/로고.png, 배경을 투명하게 바꿔 128px 로 줄인 것.
// 이름 글자가 바로 옆에 있으므로 그림 자체는 읽지 않게 둔다.
export default function BrandMark({ className = 'mark' }: { className?: string }) {
  return <Image src={logo} alt="" aria-hidden="true" className={className} unoptimized priority />;
}
