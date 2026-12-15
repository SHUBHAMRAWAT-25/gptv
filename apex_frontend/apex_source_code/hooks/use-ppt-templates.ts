import { useQuery } from '@tanstack/react-query';
import { fetchPptTemplates, FALLBACK_TEMPLATES } from '@/lib/ppt-templates';
import { PptTemplate } from '@/components/PresentationWizard/types';

export function usePptTemplates(enabled: boolean = true) {
  return useQuery<PptTemplate[]>({
    queryKey: ['ppt-templates'],
    queryFn: fetchPptTemplates,
    staleTime: 10 * 60 * 1000, // 10 minutes
    initialData: FALLBACK_TEMPLATES,
    enabled,
  });
}
