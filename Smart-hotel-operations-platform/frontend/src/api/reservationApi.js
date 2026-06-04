import api from './axiosConfig';

// Rooms
export const getAllRooms = () => api.get('/api/rooms/');
export const addRoom = (roomData) => api.post('/api/rooms', roomData);

// Reservations
export const getTodayReservations = () => api.get('/api/reservations/reservations');
export const createReservation = (data) =>
  api.post('/api/reservations/reservations', {
    ...data,
    room_id: parseInt(data.room_id, 10),
  });
export const checkIn  = (id) => api.put(`/api/reservations/reservations/${id}/checkin`);
export const checkOut = (id) => api.put(`/api/reservations/reservations/${id}/checkout`);
