import { NextResponse } from 'next/server';

export async function GET() {
  try {
    // Fetch ticker messages from the backend API
    const backendApiUrl = process.env.BACKEND_API_URL || 'http://172.17.180.59:5001';
    console.log(`[DEBUG] Fetching from backend: ${backendApiUrl}/ticker-messages`);

    const response = await fetch(`${backendApiUrl}/ticker-messages`);

    if (!response.ok) {
      console.error('Error fetching ticker messages from backend: Backend API returned status', response.status);
      return NextResponse.json(
        { success: false, message: 'Failed to fetch ticker messages from backend' },
        { status: 500 }
      );
    }

    const data: any = await response.json();
    console.log('[DEBUG] Backend response:', JSON.stringify(data));

    // Return the same format as before for frontend compatibility
    return NextResponse.json({
      success: data.success,
      data: data.data
    });
  } catch (error) {
    console.error('Error fetching ticker messages from backend:', error);
    return NextResponse.json(
      { success: false, message: 'Failed to fetch ticker messages from backend' },
      { status: 500 }
    );
  }
}

export async function POST(request: Request) {
  try {
    // Forward POST request to backend API
    const backendApiUrl = process.env.BACKEND_API_URL || 'http://127.0.0.1:5001';
    console.log(`[DEBUG] Adding ticker message to backend: ${backendApiUrl}/ticker-messages`);

    const body = await request.json();
    const response = await fetch(`${backendApiUrl}/ticker-messages`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
    });

    if (!response.ok) {
      console.error('Error adding ticker message to backend: Backend API returned status', response.status);
      const errorData = await response.json().catch(() => ({}));
      return NextResponse.json(
        { success: false, message: (errorData as any).message || 'Failed to add ticker message to backend' },
        { status: response.status }
      );
    }

    const data: any = await response.json();
    console.log('[DEBUG] Backend POST response:', JSON.stringify(data));

    // Return the same format as before for frontend compatibility
    return NextResponse.json({
      success: data.success,
      message: data.message
    });
  } catch (error) {
    console.error('Error adding ticker message to backend:', error);
    return NextResponse.json(
      { success: false, message: 'Failed to add ticker message to backend' },
      { status: 500 }
    );
  }
}