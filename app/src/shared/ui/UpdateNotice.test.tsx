import { fireEvent, render, screen } from '@testing-library/react-native';

import { UpdateNotice } from './UpdateNotice';

const URL = 'https://example.com/releases/latest';

test('opens_download_page_when_pressed', async () => {
  const onOpenUrl = jest.fn();
  await render(<UpdateNotice downloadUrl={URL} onOpenUrl={onOpenUrl} />);

  expect(screen.getByText(/atualize o app/i)).toBeOnTheScreen();
  fireEvent.press(screen.getByRole('button', { name: 'Baixar a versão nova' }));

  expect(onOpenUrl).toHaveBeenCalledWith(URL);
});
