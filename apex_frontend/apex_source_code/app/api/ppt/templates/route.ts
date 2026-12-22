import { NextRequest, NextResponse } from 'next/server';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { FALLBACK_TEMPLATES, sortTemplates } from '@/lib/ppt-templates';
import { PptTemplate } from '@/features/presentation/types';

const API_BASE_URL = resolveApexBackendBaseUrl();

export async function GET(request: NextRequest) {
  // Both helpers are async: without await, authResponse is a (truthy) Promise and the route returned it → 500.
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);

  try {
    const upstreamUrl = `${API_BASE_URL}/ppt/templates`;
    const response = await fetch(upstreamUrl, {
      method: 'GET',
      headers: {
        'Authorization': `Bearer ${jwtToken}`,
        'Content-Type': 'application/json',
      },
    });

    if (!response.ok) {
      console.warn(`[PPT Templates Proxy] Backend returned ${response.status}, using fallbacks`);
      return NextResponse.json({
        version: 1,
        default: 'nse_corporate',
        templates: FALLBACK_TEMPLATES,
        fallback: true,
      });
    }

    const data = await response.json();
    const rawTemplates = (data.templates as Record<string, unknown>[]) || [];
    const templates: PptTemplate[] = rawTemplates.map((t: Record<string, unknown>) => {
      const p = (t.palette || {}) as Record<string, string | undefined>;
      const f = (t.fonts || {}) as Record<string, string | undefined>;
      return {
        id: String(t.id || t.name),
        label: String(t.label || t.id),
        description: String(t.description || ''),
        category: (t.category as PptTemplate['category']) || 'general',
        dark: Boolean(t.dark || t.dark_mode),
        isDefault: Boolean(t.is_default || t.isDefault),
        palette: {
          bg: p.bg || (t.bg_color as string) || '#FFFFFF',
          title: p.title || (t.title_color as string) || '#1A1F5C',
          accent: p.accent || (t.accent_color as string) || '#E86A17',
          secondary: p.secondary || (t.secondary_accent as string) || '#C4281C',
          body: p.body || (t.body_color as string) || '#1E243A',
        },
        fonts: {
          title: f.title || (t.title_font as string) || 'Calibri',
          body: f.body || (t.body_font as string) || 'Calibri',
        },
        bestFor: typeof t.best_for === 'string' ? t.best_for : undefined,
      };
    });

    return NextResponse.json({
      version: data.version || 1,
      default: data.default || 'nse_corporate',
      templates: sortTemplates(templates),
      fallback: false,
    });
  } catch (error) {
    console.warn('[PPT Templates Proxy] Failed to fetch templates from backend, using fallbacks', error);
    return NextResponse.json({
      version: 1,
      default: 'nse_corporate',
      templates: FALLBACK_TEMPLATES,
      fallback: true,
    });
  }
}
