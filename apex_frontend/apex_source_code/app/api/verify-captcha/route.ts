
import { NextResponse } from 'next/server';
import request from 'request';

export async function POST(req: Request) {
  try {
    const { token } = await req.json();
    const secretKey = process.env.RECAPTCHA_SECRET_KEY;
    if (!token || !secretKey) {
      return NextResponse.json(
        { success: false, message: 'Missing token or secret key' },
        { status: 400 }
      );
    }
    const verifyUrl = `https://www.google.com/recaptcha/api/siteverify?secret=${secretKey}&response=${token}`;
    const proxyHost = process.env.PROXY_HOST;
    const proxyPort = process.env.PROXY_PORT;
    const proxyUrl = `http://${proxyHost}:${proxyPort}`;

    const useProxy = process.env.USE_PROXY === 'true';  // use proxy 

    const data: any = await new Promise((resolve, reject) => {
      const options: any = {
        method: 'POST',
        url: verifyUrl,
        headers: {},
        rejectUnauthorized: false,
      };

      if (useProxy) {
        console.log(`Using Proxy====>`, useProxy);
        options.proxy = proxyUrl;
      } else {
        console.log(`Not using Proxy, sending directlty to google `);
      }

      request(options, (error: any, _response: any, body: any) => {
        if (error) return reject(error);
        try {
          const parsed = JSON.parse(body);
          resolve(parsed);
        } catch (err) {
          reject(err);
        }
      });
    });

    if (data.success) {
      return NextResponse.json({ success: true });
    } else {
      return NextResponse.json(
        { success: false, errorCodes: data['error-codes'] },
        { status: 400 }
      );
    }
  } catch (error: any) {
    console.error('reCAPTCHA verification error:', error.message || error);
    return NextResponse.json(
      { success: false, message: 'Verification failed' },
      { status: 400 }
    );
  }
}