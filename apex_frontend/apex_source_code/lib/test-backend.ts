/**
 * Test script to check backend responses
 * Run this to see what the backend is actually returning
 */

export async function testBackendResponse() {
  try {
    console.log('Testing backend chat endpoint...');

    const response = await fetch('http://127.0.0.1:9010/chat', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        user: process.env.NEXT_PUBLIC_IDAM_FALLBACK_USER || 'testuser',
        tool_id: 'chatbot',
        message: 'hello',
        session_id: '00000000-0000-0000-0000-000000000000',
        chat_id: null,
        files: null,
        action: null,
        department_qa: null,
        document_qa: null,
        qa_schemas: null,
        mode: 'chat',
        detailed: false,
      }),
    });

    console.log('Backend response status:', response.status);
    console.log('Backend response headers:', Object.fromEntries(response.headers.entries()));

    const contentType = response.headers.get('content-type');
    if (contentType && contentType.includes('application/json')) {
      const json = await response.json();
      console.log('Backend JSON response:', JSON.stringify(json, null, 2));
    } else {
      const text = await response.text();
      console.log('Backend text response:', text);
    }

  } catch (error) {
    console.error('Error testing backend:', error);
  }
}

// Uncomment to run the test
// testBackendResponse();